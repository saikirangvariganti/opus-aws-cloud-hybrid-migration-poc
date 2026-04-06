"""
test_hybrid_migration.py — pytest tests for opus-aws-cloud-hybrid-migration-poc

Tests cover:
- migration_assessment.py (MigrationAssessor, VMAssessment, AssessmentReport)
- ec2_windows_setup.py (EC2WindowsSetup, SetupReport, SetupStep)
- hybrid_health.py (HybridHealthMonitor, HybridHealthReport, ResourceCheck)
- Terraform configuration files
- GitHub Actions workflow
- Integration scenarios
"""

import json
import os
import sys
import tempfile
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))


# ─── migration_assessment.py Tests ───────────────────────────────────────────

class TestReadinessFactor:
    def test_factor_creation(self):
        from migration_assessment import ReadinessFactor
        f = ReadinessFactor("CPU", 90, "READY", "Normal CPU")
        assert f.name == "CPU"
        assert f.score == 90
        assert f.status == "READY"

    def test_factor_defaults(self):
        from migration_assessment import ReadinessFactor
        f = ReadinessFactor("Memory", 50, "WARN")
        assert f.notes == ""
        assert f.recommended_action == ""

    @pytest.mark.parametrize("status", ["READY", "WARN", "BLOCKED"])
    def test_valid_statuses(self, status):
        from migration_assessment import ReadinessFactor
        f = ReadinessFactor("X", 100, status)
        assert f.status == status


class TestMigrationAssessor:
    @pytest.fixture
    def assessor(self):
        from migration_assessment import MigrationAssessor
        return MigrationAssessor()

    @pytest.fixture
    def normal_vm(self):
        return {"name": "vm-01", "uuid": "vm-001", "host": "esxi-01",
                "os": "Windows Server 2022", "cpus": 4, "mem_gb": 8,
                "disk_gb": 80, "nics": 2, "state": "poweredOn"}

    @pytest.fixture
    def large_vm(self):
        return {"name": "vm-big", "uuid": "vm-002", "host": "esxi-02",
                "os": "Windows Server 2019", "cpus": 48, "mem_gb": 256,
                "disk_gb": 5000, "nics": 6, "state": "poweredOn"}

    @pytest.fixture
    def legacy_vm(self):
        return {"name": "legacy", "uuid": "vm-003", "host": "esxi-01",
                "os": "Windows Server 2008 R2", "cpus": 2, "mem_gb": 4,
                "disk_gb": 40, "nics": 1, "state": "poweredOn"}

    def test_assess_cpu_normal(self, assessor, normal_vm):
        factor = assessor.assess_cpu(normal_vm)
        assert factor.status == "READY"
        assert factor.score == 100

    def test_assess_cpu_large(self, assessor, large_vm):
        # 48 cpus > 32, triggers WARN
        factor = assessor.assess_cpu(large_vm)
        assert factor.status in ("WARN", "BLOCKED")

    def test_assess_memory_normal(self, assessor, normal_vm):
        factor = assessor.assess_memory(normal_vm)
        assert factor.status == "READY"

    def test_assess_memory_large(self, assessor, large_vm):
        # 256 GB > 192 GB = WARN
        factor = assessor.assess_memory(large_vm)
        assert factor.status in ("WARN", "BLOCKED")

    def test_assess_storage_normal(self, assessor, normal_vm):
        factor = assessor.assess_storage(normal_vm)
        assert factor.status == "READY"
        assert factor.score == 100

    def test_assess_storage_large(self, assessor, large_vm):
        # 5000 GB > 2000 GB = WARN
        factor = assessor.assess_storage(large_vm)
        assert factor.status == "WARN"

    def test_assess_network_normal(self, assessor, normal_vm):
        factor = assessor.assess_network(normal_vm)
        assert factor.status == "READY"

    def test_assess_os_modern(self, assessor, normal_vm):
        factor = assessor.assess_os(normal_vm)
        assert factor.status == "READY"

    def test_assess_os_legacy(self, assessor, legacy_vm):
        factor = assessor.assess_os(legacy_vm)
        assert factor.status == "WARN"  # EOL OS = WARN

    def test_assess_os_2008(self, assessor, legacy_vm):
        factor = assessor.assess_os(legacy_vm)
        assert "2008" in factor.notes or "End-of-life" in factor.notes

    def test_assess_powered_on(self, assessor, normal_vm):
        factor = assessor.assess_power_state(normal_vm)
        assert factor.status == "READY"

    def test_assess_powered_off(self, assessor, normal_vm):
        normal_vm["state"] = "poweredOff"
        factor = assessor.assess_power_state(normal_vm)
        assert factor.status == "READY"

    def test_ec2_recommendation(self, assessor, normal_vm):
        ec2_type, cost = assessor.recommend_ec2_type(normal_vm)
        assert len(ec2_type) > 0
        assert cost > 0

    def test_assess_vm_returns_object(self, assessor, normal_vm):
        from migration_assessment import VMAssessment
        result = assessor.assess_vm(normal_vm)
        assert isinstance(result, VMAssessment)
        assert result.overall_score >= 0

    def test_assess_vm_normal_ready(self, assessor, normal_vm):
        result = assessor.assess_vm(normal_vm)
        assert result.migration_ready is True

    def test_assess_vm_has_factors(self, assessor, normal_vm):
        result = assessor.assess_vm(normal_vm)
        assert len(result.factors) == 6

    def test_run_assessment(self, assessor):
        from migration_assessment import DEMO_VMS
        report = assessor.run_assessment(DEMO_VMS, "vcenter.corp.local")
        assert report.total_vms == len(DEMO_VMS)
        assert report.ready_count + report.warn_count + report.blocked_count == len(DEMO_VMS)

    def test_assessment_report_summary(self, assessor):
        from migration_assessment import DEMO_VMS
        report = assessor.run_assessment(DEMO_VMS, "vcenter.corp.local")
        assert len(report.summary_notes) > 0
        assert "VMs" in report.summary_notes

    def test_report_serialisable(self, assessor):
        from migration_assessment import DEMO_VMS
        report = assessor.run_assessment(DEMO_VMS, "vcenter.corp.local")
        json_str = json.dumps(asdict(report))
        data = json.loads(json_str)
        assert "assessments" in data


# ─── ec2_windows_setup.py Tests ──────────────────────────────────────────────

class TestSetupStep:
    def test_step_creation(self):
        from ec2_windows_setup import SetupStep
        s = SetupStep(step="Install Agent", status="SUCCESS", duration_s=1.5, message="OK")
        assert s.step == "Install Agent"
        assert s.status == "SUCCESS"

    def test_step_defaults(self):
        from ec2_windows_setup import SetupStep
        s = SetupStep(step="Test", status="PENDING")
        assert s.duration_s == 0.0
        assert s.command_id == ""


class TestEC2WindowsSetup:
    @pytest.fixture
    def setup(self):
        from ec2_windows_setup import EC2WindowsSetup
        return EC2WindowsSetup(
            instance_id="i-0123456789abcdef0",
            region="eu-west-2",
            domain_name="corp.local",
            dry_run=True
        )

    def test_setup_init(self, setup):
        assert setup.instance_id == "i-0123456789abcdef0"
        assert setup.dry_run is True

    def test_verify_instance_dryrun(self, setup):
        msg = setup.verify_instance_running()
        assert "simulated" in msg.lower()
        assert len(setup.report.instance_info) > 0

    def test_wait_for_ssm_dryrun(self, setup):
        msg = setup.wait_for_ssm_agent()
        assert "simulated" in msg.lower()

    def test_cloudwatch_agent_dryrun(self, setup):
        msg = setup.install_cloudwatch_agent()
        assert "simulated" in msg.lower()

    def test_windows_updates_dryrun(self, setup):
        msg = setup.configure_windows_updates()
        assert "simulated" in msg.lower()

    def test_patch_baseline_dryrun(self, setup):
        msg = setup.run_patch_baseline()
        assert "simulated" in msg.lower()

    def test_domain_join_dryrun(self, setup):
        msg = setup.simulate_domain_join()
        assert "corp.local" in msg or "domain" in msg.lower()

    def test_domain_join_skipped_when_no_domain(self):
        from ec2_windows_setup import EC2WindowsSetup
        s = EC2WindowsSetup("i-001", "eu-west-2", domain_name="", dry_run=True)
        msg = s.simulate_domain_join()
        assert "skipped" in msg.lower()

    def test_tag_instance_dryrun(self, setup):
        msg = setup.tag_instance()
        assert "simulated" in msg.lower()

    def test_full_run_dryrun(self, setup):
        report = setup.run()
        assert len(report.steps) >= 6
        assert report.overall in ("SUCCESS", "PARTIAL", "FAILED")

    def test_compute_overall_success(self, setup):
        report = setup.run()
        statuses = [s.status for s in report.steps]
        if all(s in ("SUCCESS", "SKIPPED") for s in statuses):
            assert report.overall == "SUCCESS"

    def test_report_serialisable(self, setup):
        report = setup.run()
        json_str = json.dumps(asdict(report))
        data = json.loads(json_str)
        assert "steps" in data
        assert "instance_id" in data


# ─── hybrid_health.py Tests ───────────────────────────────────────────────────

class TestResourceCheck:
    def test_check_creation(self):
        from hybrid_health import ResourceCheck
        c = ResourceCheck("AWS", "EC2", "app-01", "HEALTHY", "CPU", "35%")
        assert c.source == "AWS"
        assert c.status == "HEALTHY"

    def test_check_defaults(self):
        from hybrid_health import ResourceCheck
        c = ResourceCheck("ON-PREM", "VM", "legacy", "WARN")
        assert c.metric == ""
        assert c.message == ""


class TestHybridHealthReport:
    def test_report_init(self):
        from hybrid_health import HybridHealthReport
        r = HybridHealthReport(
            timestamp="2025-04-01T00:00:00Z",
            aws_region="eu-west-2",
            vcenter="vcenter.local"
        )
        assert r.overall == "UNKNOWN"
        assert r.aws_checks == 0

    def test_add_check_aws(self):
        from hybrid_health import HybridHealthReport, ResourceCheck
        r = HybridHealthReport("2025-04-01T00:00:00Z", "eu-west-2", "")
        r.add(ResourceCheck("AWS", "EC2", "srv", "HEALTHY"))
        assert r.aws_checks == 1
        assert r.onprem_checks == 0

    def test_add_check_onprem(self):
        from hybrid_health import HybridHealthReport, ResourceCheck
        r = HybridHealthReport("2025-04-01T00:00:00Z", "eu-west-2", "vc")
        r.add(ResourceCheck("ON-PREM", "VM", "vm-01", "HEALTHY"))
        assert r.onprem_checks == 1

    def test_compute_overall_healthy(self):
        from hybrid_health import HybridHealthReport, ResourceCheck
        r = HybridHealthReport("2025-04-01T00:00:00Z", "eu-west-2", "vc")
        for _ in range(4):
            r.add(ResourceCheck("AWS", "EC2", "srv", "HEALTHY"))
        r.compute_overall()
        assert r.overall == "HEALTHY"
        assert r.overall_aws == "HEALTHY"

    def test_compute_overall_critical(self):
        from hybrid_health import HybridHealthReport, ResourceCheck
        r = HybridHealthReport("2025-04-01T00:00:00Z", "eu-west-2", "vc")
        r.add(ResourceCheck("AWS", "EC2", "srv", "CRITICAL"))
        r.compute_overall()
        assert r.overall == "CRITICAL"


class TestHybridHealthMonitor:
    @pytest.fixture
    def monitor(self):
        from hybrid_health import HybridHealthMonitor
        return HybridHealthMonitor(
            aws_region="eu-west-2",
            vcenter="vcenter.corp.local",
            dry_run=True
        )

    def test_monitor_init(self, monitor):
        assert monitor.dry_run is True
        assert monitor.aws_region == "eu-west-2"

    def test_check_ec2_instances(self, monitor):
        monitor.check_aws_ec2_instances()
        aws_ec2 = [c for c in monitor.report.checks if c.resource_type == "EC2"]
        assert len(aws_ec2) >= 1

    def test_check_ebs_volumes(self, monitor):
        monitor.check_aws_ebs_volumes()
        ebs = [c for c in monitor.report.checks if c.resource_type == "EBS"]
        assert len(ebs) >= 1

    def test_check_vpc_security(self, monitor):
        monitor.check_aws_vpc_and_security()
        vpc = [c for c in monitor.report.checks if c.resource_type == "VPC"]
        assert len(vpc) >= 1

    def test_check_iam(self, monitor):
        monitor.check_aws_iam()
        iam = [c for c in monitor.report.checks if c.resource_type == "IAM Role"]
        assert len(iam) >= 1

    def test_check_onprem_vms(self, monitor):
        monitor.check_onprem_vms()
        vms = [c for c in monitor.report.checks if c.source == "ON-PREM" and c.resource_type == "VMware VM"]
        assert len(vms) >= 1

    def test_check_onprem_datastores(self, monitor):
        monitor.check_onprem_datastores()
        ds = [c for c in monitor.report.checks if c.resource_type == "Datastore"]
        assert len(ds) >= 1

    def test_check_onprem_hosts(self, monitor):
        monitor.check_onprem_hosts()
        hosts = [c for c in monitor.report.checks if c.resource_type == "ESXi Host"]
        assert len(hosts) >= 1

    def test_full_run(self, monitor):
        report = monitor.run()
        assert report.overall in ("HEALTHY", "WARN", "CRITICAL")
        assert len(report.checks) >= 6

    def test_both_sources_present(self, monitor):
        report = monitor.run()
        sources = {c.source for c in report.checks}
        assert "AWS" in sources
        assert "ON-PREM" in sources

    def test_report_serialisable(self, monitor):
        report = monitor.run()
        json_str = json.dumps(asdict(report))
        data = json.loads(json_str)
        assert "checks" in data
        assert "overall" in data


# ─── Terraform Tests ──────────────────────────────────────────────────────────

class TestTerraformConfig:
    @pytest.fixture
    def tf_dir(self):
        return Path(__file__).parent.parent / "terraform"

    def test_main_tf_exists(self, tf_dir):
        assert (tf_dir / "main.tf").exists()

    def test_variables_tf_exists(self, tf_dir):
        assert (tf_dir / "variables.tf").exists()

    def test_outputs_tf_exists(self, tf_dir):
        assert (tf_dir / "outputs.tf").exists()

    def test_main_tf_aws_provider(self, tf_dir):
        content = (tf_dir / "main.tf").read_text(encoding="utf-8")
        assert 'provider "aws"' in content

    def test_main_tf_ec2_instance(self, tf_dir):
        content = (tf_dir / "main.tf").read_text(encoding="utf-8")
        assert "aws_instance" in content

    def test_main_tf_vpc(self, tf_dir):
        content = (tf_dir / "main.tf").read_text(encoding="utf-8")
        assert "aws_vpc" in content

    def test_main_tf_ebs_volumes(self, tf_dir):
        content = (tf_dir / "main.tf").read_text(encoding="utf-8")
        assert "aws_ebs_volume" in content

    def test_main_tf_iam_role(self, tf_dir):
        content = (tf_dir / "main.tf").read_text(encoding="utf-8")
        assert "aws_iam_role" in content

    def test_main_tf_s3_bucket(self, tf_dir):
        content = (tf_dir / "main.tf").read_text(encoding="utf-8")
        assert "aws_s3_bucket" in content

    def test_main_tf_encrypted_ebs(self, tf_dir):
        content = (tf_dir / "main.tf").read_text(encoding="utf-8")
        assert "encrypted" in content

    def test_variables_region_default_eu(self, tf_dir):
        content = (tf_dir / "variables.tf").read_text(encoding="utf-8")
        assert "eu-west-2" in content

    def test_outputs_has_public_ip(self, tf_dir):
        content = (tf_dir / "outputs.tf").read_text(encoding="utf-8")
        assert "public_ip" in content

    def test_outputs_has_s3_bucket(self, tf_dir):
        content = (tf_dir / "outputs.tf").read_text(encoding="utf-8")
        assert "s3_bucket" in content.lower() or "migration_s3" in content


# ─── GitHub Actions Tests ─────────────────────────────────────────────────────

class TestGitHubActionsWorkflow:
    @pytest.fixture
    def workflow_path(self):
        return Path(__file__).parent.parent / ".github" / "workflows" / "terraform.yml"

    def test_workflow_exists(self, workflow_path):
        assert workflow_path.exists()

    def test_workflow_has_terraform_steps(self, workflow_path):
        content = workflow_path.read_text(encoding="utf-8")
        assert "hashicorp/setup-terraform" in content

    def test_workflow_has_aws_credentials(self, workflow_path):
        content = workflow_path.read_text(encoding="utf-8")
        assert "aws-actions/configure-aws-credentials" in content

    def test_workflow_triggers_on_main(self, workflow_path):
        content = workflow_path.read_text(encoding="utf-8")
        assert "main" in content

    def test_workflow_has_plan_job(self, workflow_path):
        content = workflow_path.read_text(encoding="utf-8")
        assert "plan" in content.lower()

    def test_workflow_has_apply_job(self, workflow_path):
        content = workflow_path.read_text(encoding="utf-8")
        assert "apply" in content.lower()


# ─── Integration Tests ────────────────────────────────────────────────────────

class TestIntegration:
    def test_full_assessment_pipeline(self):
        from migration_assessment import MigrationAssessor, DEMO_VMS
        assessor = MigrationAssessor()
        report = assessor.run_assessment(DEMO_VMS, "vcenter.corp.local")
        assert report.ready_count >= 1
        assert report.total_vms == len(DEMO_VMS)

    def test_full_ec2_setup_pipeline(self):
        from ec2_windows_setup import EC2WindowsSetup
        setup = EC2WindowsSetup("i-0test", "eu-west-2", "corp.local", dry_run=True)
        report = setup.run()
        assert report.overall in ("SUCCESS", "PARTIAL")

    def test_full_hybrid_health_pipeline(self):
        from hybrid_health import HybridHealthMonitor
        monitor = HybridHealthMonitor("eu-west-2", "vcenter.local", dry_run=True)
        report = monitor.run()
        assert report.overall in ("HEALTHY", "WARN", "CRITICAL")

    def test_readme_present(self):
        readme = Path(__file__).parent.parent / "README.md"
        assert readme.exists()
        content = readme.read_text(encoding="utf-8")
        assert len(content) > 500
        assert "AWS" in content

    def test_requirements_txt_present(self):
        assert (Path(__file__).parent.parent / "requirements.txt").exists()

    def test_gitignore_present(self):
        assert (Path(__file__).parent.parent / ".gitignore").exists()

    def test_all_key_files_present(self):
        root = Path(__file__).parent.parent
        required = [
            "README.md",
            "requirements.txt",
            ".gitignore",
            "scripts/migration_assessment.py",
            "scripts/ec2_windows_setup.py",
            "scripts/hybrid_health.py",
            "terraform/main.tf",
            "terraform/variables.tf",
            "terraform/outputs.tf",
            ".github/workflows/terraform.yml",
        ]
        for f in required:
            assert (root / f).exists(), f"Missing: {f}"
