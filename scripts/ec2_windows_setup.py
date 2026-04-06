#!/usr/bin/env python3
"""
ec2_windows_setup.py — EC2 Windows Server Post-Provision Setup

Automates post-provisioning configuration of EC2 Windows Server instances:
- Domain join simulation via SSM Run Command
- AWS Patch Manager baseline assignment
- CloudWatch agent installation
- Instance tagging and inventory

Usage:
    python ec2_windows_setup.py --instance-id i-0123456789abcdef0 --region eu-west-2
    python ec2_windows_setup.py --instance-id i-0123456789abcdef0 --domain-name corp.local
    python ec2_windows_setup.py --demo  # Simulate without real AWS calls
"""

import argparse
import datetime
import json
import os
import sys
import time
from dataclasses import dataclass, field, asdict
from typing import List, Optional


# ─── Data Classes ─────────────────────────────────────────────────────────────

@dataclass
class SetupStep:
    step: str
    status: str          # PENDING | RUNNING | SUCCESS | SKIPPED | FAILED
    duration_s: float = 0.0
    message: str = ""
    command_id: str = ""


@dataclass
class SetupReport:
    instance_id: str
    region: str
    timestamp: str
    steps: List[SetupStep] = field(default_factory=list)
    overall: str = "UNKNOWN"
    instance_info: dict = field(default_factory=dict)

    def add_step(self, step: SetupStep):
        self.steps.append(step)

    def compute_overall(self):
        if any(s.status == "FAILED" for s in self.steps):
            self.overall = "FAILED"
        elif all(s.status in ("SUCCESS", "SKIPPED") for s in self.steps):
            self.overall = "SUCCESS"
        else:
            self.overall = "PARTIAL"


# ─── Setup Automation ─────────────────────────────────────────────────────────

class EC2WindowsSetup:
    # AWS Patch Manager baseline for Windows
    PATCH_BASELINE_NAME = "AWS-DefaultPatchBaseline"

    def __init__(self, instance_id: str, region: str, domain_name: str = "",
                 domain_ou: str = "", dry_run: bool = True):
        self.instance_id = instance_id
        self.region = region
        self.domain_name = domain_name
        self.domain_ou = domain_ou
        self.dry_run = dry_run
        self.report = SetupReport(
            instance_id=instance_id,
            region=region,
            timestamp=datetime.datetime.utcnow().isoformat() + "Z"
        )
        self._ssm = None
        self._ec2 = None

    def _get_boto3_clients(self):
        """Initialise boto3 clients (only when not in dry-run)."""
        if self.dry_run:
            return False
        try:
            import boto3
            self._ssm = boto3.client("ssm", region_name=self.region)
            self._ec2 = boto3.client("ec2", region_name=self.region)
            return True
        except ImportError:
            return False

    def _run_ssm_command(self, document: str, parameters: dict, timeout: int = 300) -> dict:
        """Send SSM Run Command and wait for result."""
        if self.dry_run:
            return {"Status": "Success", "CommandId": "sim-cmd-001", "Output": "Simulated success"}

        response = self._ssm.send_command(
            InstanceIds=[self.instance_id],
            DocumentName=document,
            Parameters=parameters,
            TimeoutSeconds=timeout
        )
        command_id = response["Command"]["CommandId"]

        # Wait for completion
        deadline = time.time() + timeout
        while time.time() < deadline:
            time.sleep(10)
            invocation = self._ssm.get_command_invocation(
                CommandId=command_id,
                InstanceId=self.instance_id
            )
            status = invocation["Status"]
            if status in ("Success", "Failed", "Cancelled", "TimedOut"):
                return {
                    "Status": status,
                    "CommandId": command_id,
                    "Output": invocation.get("StandardOutputContent", "")
                }
        return {"Status": "TimedOut", "CommandId": command_id, "Output": ""}

    def _exec_step(self, step_name: str, fn, *args, **kwargs) -> SetupStep:
        step = SetupStep(step=step_name, status="RUNNING")
        start = time.time()
        try:
            msg = fn(*args, **kwargs)
            step.status = "SUCCESS"
            step.message = msg or "OK"
        except Exception as e:
            step.status = "FAILED"
            step.message = str(e)
        step.duration_s = round(time.time() - start, 3)
        self.report.add_step(step)
        return step

    # ─── Individual Setup Steps ─────────────────────────────────────────────

    def verify_instance_running(self) -> str:
        if self.dry_run:
            self.report.instance_info = {
                "InstanceId": self.instance_id,
                "State": "running",
                "InstanceType": "t3.medium",
                "Platform": "windows",
                "PublicIpAddress": "1.2.3.4",
                "PrivateIpAddress": "10.10.1.50"
            }
            return f"Instance {self.instance_id} is running (simulated)"
        ec2_info = self._ec2.describe_instances(InstanceIds=[self.instance_id])
        instance = ec2_info["Reservations"][0]["Instances"][0]
        state = instance["State"]["Name"]
        if state != "running":
            raise RuntimeError(f"Instance is {state}, expected running")
        self.report.instance_info = {
            "InstanceId": instance.get("InstanceId"),
            "State": state,
            "InstanceType": instance.get("InstanceType"),
            "Platform": instance.get("Platform", "linux"),
            "PublicIpAddress": instance.get("PublicIpAddress"),
            "PrivateIpAddress": instance.get("PrivateIpAddress")
        }
        return f"Instance {self.instance_id} is running"

    def wait_for_ssm_agent(self) -> str:
        if self.dry_run:
            return f"SSM Agent online on {self.instance_id} (simulated)"
        deadline = time.time() + 300
        while time.time() < deadline:
            response = self._ssm.describe_instance_information(
                Filters=[{"Key": "InstanceIds", "Values": [self.instance_id]}]
            )
            instances = response.get("InstanceInformationList", [])
            if instances and instances[0].get("PingStatus") == "Online":
                return f"SSM Agent online on {self.instance_id}"
            time.sleep(15)
        raise RuntimeError("SSM Agent did not come online within 5 minutes")

    def set_computer_name(self) -> str:
        if self.dry_run:
            return f"Computer name set to {self.instance_id[-8:].upper()} (simulated)"
        result = self._run_ssm_command(
            "AWS-RunPowerShellScript",
            {"commands": [f"Rename-Computer -NewName '{self.instance_id[-8:].upper()}' -Restart"]}
        )
        if result["Status"] != "Success":
            raise RuntimeError(f"Computer rename failed: {result['Output']}")
        return f"Computer renamed; restart pending"

    def install_cloudwatch_agent(self) -> str:
        if self.dry_run:
            return "CloudWatch Agent installed and configured (simulated)"
        result = self._run_ssm_command(
            "AWS-ConfigureAWSPackage",
            {"action": ["Install"], "name": ["AmazonCloudWatchAgent"]}
        )
        if result["Status"] != "Success":
            raise RuntimeError(f"CloudWatch Agent install failed")
        return "CloudWatch Agent installed successfully"

    def configure_windows_updates(self) -> str:
        ps_script = r"""
$updateSvc = New-Object -ComObject Microsoft.Update.ServiceManager
$wsusFound = $updateSvc.Services | Where-Object { $_.Name -like '*WSUS*' }
if ($wsusFound) {
    Write-Output "WSUS configured"
} else {
    # Set Windows Update to use Windows Update (not WSUS if not joined to domain)
    $AUSettings = (New-Object -com "Microsoft.Update.AutoUpdate").Settings
    $AUSettings.NotificationLevel = 3
    $AUSettings.Save()
    Write-Output "Windows Update configured for automatic download"
}
""".strip()
        if self.dry_run:
            return "Windows Update settings configured (simulated)"
        result = self._run_ssm_command("AWS-RunPowerShellScript", {"commands": [ps_script]})
        if result["Status"] != "Success":
            raise RuntimeError(f"Windows Update config failed")
        return "Windows Update configured"

    def run_patch_baseline(self) -> str:
        if self.dry_run:
            return f"Patch scan initiated against {self.PATCH_BASELINE_NAME} (simulated)"
        result = self._run_ssm_command(
            "AWS-RunPatchBaseline",
            {"Operation": ["Scan"], "RebootOption": ["NoReboot"]}
        )
        if result["Status"] != "Success":
            raise RuntimeError(f"Patch baseline scan failed")
        return f"Patch scan complete — baseline: {self.PATCH_BASELINE_NAME}"

    def simulate_domain_join(self) -> str:
        if not self.domain_name:
            return "Domain join skipped — no domain specified"

        ps_script = f"""
# Domain join simulation (requires AD credentials in production)
$domain = "{self.domain_name}"
$ou = "{self.domain_ou or 'default OU'}"
Write-Output "Simulating domain join to $domain (OU: $ou)"
Write-Output "In production: Add-Computer -DomainName $domain -OUPath $ou -Restart"
"""
        if self.dry_run:
            return f"Domain join simulated for {self.domain_name} (dry-run)"
        result = self._run_ssm_command("AWS-RunPowerShellScript", {"commands": [ps_script]})
        return f"Domain join command sent for {self.domain_name}"

    def tag_instance(self) -> str:
        tags = {
            "MigrationDate": datetime.date.today().isoformat(),
            "SetupBy": "ec2_windows_setup.py",
            "DomainName": self.domain_name or "standalone",
            "Region": self.region,
        }
        if self.dry_run:
            return f"Instance tagged: {json.dumps(tags)} (simulated)"
        tag_list = [{"Key": k, "Value": v} for k, v in tags.items()]
        self._ec2.create_tags(Resources=[self.instance_id], Tags=tag_list)
        return f"Instance tagged with {len(tag_list)} tags"

    def enable_detailed_monitoring(self) -> str:
        if self.dry_run:
            return "Detailed CloudWatch monitoring enabled (simulated)"
        self._ec2.monitor_instances(InstanceIds=[self.instance_id])
        return "Detailed monitoring enabled"

    # ─── Full Setup ─────────────────────────────────────────────────────────

    def run(self) -> SetupReport:
        print(f"\nEC2 Windows Setup: {self.instance_id} [{self.region}]")
        print(f"Domain: {self.domain_name or 'N/A'} | Dry-run: {self.dry_run}\n")

        if not self.dry_run:
            self._get_boto3_clients()

        steps = [
            ("Verify Instance Running",         self.verify_instance_running),
            ("Wait for SSM Agent",              self.wait_for_ssm_agent),
            ("Install CloudWatch Agent",        self.install_cloudwatch_agent),
            ("Configure Windows Updates",       self.configure_windows_updates),
            ("Run Patch Baseline Scan",         self.run_patch_baseline),
            ("Domain Join",                     self.simulate_domain_join),
            ("Tag Instance",                    self.tag_instance),
            ("Enable Detailed Monitoring",      self.enable_detailed_monitoring),
        ]

        for step_name, fn in steps:
            step = self._exec_step(step_name, fn)
            icon = "OK" if step.status == "SUCCESS" else ("--" if step.status == "SKIPPED" else "FAIL")
            print(f"  [{icon}] {step_name}: {step.message}")

        self.report.compute_overall()
        return self.report


# ─── Reporter ─────────────────────────────────────────────────────────────────

def print_summary(report: SetupReport, json_output: bool = False):
    if json_output:
        print(json.dumps(asdict(report), indent=2))
        return

    print("\n" + "=" * 70)
    print(f"  EC2 WINDOWS SETUP REPORT")
    print(f"  Instance: {report.instance_id} | Region: {report.region}")
    print(f"  Overall: {report.overall}")
    print("-" * 70)
    for step in report.steps:
        icon = "OK" if step.status == "SUCCESS" else ("--" if step.status == "SKIPPED" else "!!")
        print(f"  [{icon}] {step.step} ({step.duration_s:.2f}s): {step.message}")
    print("=" * 70)


# ─── Main ─────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="EC2 Windows Server Post-Provision Setup")
    parser.add_argument("--instance-id", default="i-0123456789abcdef0")
    parser.add_argument("--region", default="eu-west-2")
    parser.add_argument("--domain-name", default="")
    parser.add_argument("--domain-ou", default="")
    parser.add_argument("--demo", action="store_true", help="Run in dry-run/demo mode")
    parser.add_argument("--live", action="store_true", help="Run against real AWS instance")
    parser.add_argument("--json-output", action="store_true")
    parser.add_argument("--output-file", default="")
    args = parser.parse_args()

    dry_run = not args.live

    setup = EC2WindowsSetup(
        instance_id=args.instance_id,
        region=args.region,
        domain_name=args.domain_name,
        domain_ou=args.domain_ou,
        dry_run=dry_run
    )

    report = setup.run()
    print_summary(report, json_output=args.json_output)

    if args.output_file:
        os.makedirs(os.path.dirname(args.output_file) if os.path.dirname(args.output_file) else ".", exist_ok=True)
        with open(args.output_file, "w", encoding="utf-8") as f:
            json.dump(asdict(report), f, indent=2)
        print(f"Report saved: {args.output_file}")

    return 0 if report.overall in ("SUCCESS", "PARTIAL") else 1


if __name__ == "__main__":
    sys.exit(main())
