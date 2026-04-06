#!/usr/bin/env python3
"""
migration_assessment.py — VMware to AWS Cloud Readiness Assessment

Assesses on-premises VMware VMs for readiness to migrate to AWS EC2.
Generates a scored report per VM covering CPU, memory, storage,
network, and OS compatibility factors.

Usage:
    python migration_assessment.py --vcenter vcenter.corp.local
    python migration_assessment.py --vcenter vcenter.corp.local --output report.json
    python migration_assessment.py --demo   # Run with simulated data
"""

import argparse
import datetime
import json
import os
import sys
from dataclasses import dataclass, field, asdict
from typing import List, Optional


# ─── Data Classes ─────────────────────────────────────────────────────────────

@dataclass
class ReadinessFactor:
    name: str
    score: int          # 0-100
    status: str         # READY | WARN | BLOCKED
    notes: str = ""
    recommended_action: str = ""


@dataclass
class VMAssessment:
    vm_name: str
    vm_uuid: str
    host: str
    os_type: str
    num_cpus: int
    memory_gb: float
    disk_gb: float
    network_adapters: int
    power_state: str
    factors: List[ReadinessFactor] = field(default_factory=list)
    overall_score: int = 0
    migration_ready: bool = False
    recommended_ec2_type: str = ""
    estimated_monthly_cost_usd: float = 0.0
    notes: str = ""


@dataclass
class AssessmentReport:
    vcenter: str
    timestamp: str
    total_vms: int = 0
    ready_count: int = 0
    warn_count: int = 0
    blocked_count: int = 0
    assessments: List[VMAssessment] = field(default_factory=list)
    summary_notes: str = ""


# ─── EC2 Sizing Map ───────────────────────────────────────────────────────────

EC2_SIZING = [
    {"type": "t3.medium",    "vcpu": 2,  "mem_gb": 4,   "cost_usd": 30.67},
    {"type": "t3.large",     "vcpu": 2,  "mem_gb": 8,   "cost_usd": 61.34},
    {"type": "t3.xlarge",    "vcpu": 4,  "mem_gb": 16,  "cost_usd": 122.69},
    {"type": "t3.2xlarge",   "vcpu": 8,  "mem_gb": 32,  "cost_usd": 245.38},
    {"type": "m6i.large",    "vcpu": 2,  "mem_gb": 8,   "cost_usd": 68.40},
    {"type": "m6i.xlarge",   "vcpu": 4,  "mem_gb": 16,  "cost_usd": 136.80},
    {"type": "m6i.2xlarge",  "vcpu": 8,  "mem_gb": 32,  "cost_usd": 273.60},
    {"type": "m6i.4xlarge",  "vcpu": 16, "mem_gb": 64,  "cost_usd": 547.20},
    {"type": "m6i.8xlarge",  "vcpu": 32, "mem_gb": 128, "cost_usd": 1094.40},
    {"type": "c6i.xlarge",   "vcpu": 4,  "mem_gb": 8,   "cost_usd": 122.69},
    {"type": "r6i.xlarge",   "vcpu": 4,  "mem_gb": 32,  "cost_usd": 182.50},
    {"type": "r6i.2xlarge",  "vcpu": 8,  "mem_gb": 64,  "cost_usd": 365.00},
]

# Simulated on-prem VM inventory for demo mode
DEMO_VMS = [
    {"name": "app-server-01",  "uuid": "vm-001", "host": "esxi-01.corp.local",
     "os": "Windows Server 2016", "cpus": 4, "mem_gb": 8,  "disk_gb": 80,  "nics": 2, "state": "poweredOn"},
    {"name": "db-server-01",   "uuid": "vm-002", "host": "esxi-01.corp.local",
     "os": "Windows Server 2019", "cpus": 8, "mem_gb": 32, "disk_gb": 500, "nics": 2, "state": "poweredOn"},
    {"name": "web-server-01",  "uuid": "vm-003", "host": "esxi-02.corp.local",
     "os": "Windows Server 2016", "cpus": 2, "mem_gb": 4,  "disk_gb": 40,  "nics": 1, "state": "poweredOn"},
    {"name": "legacy-app-01",  "uuid": "vm-004", "host": "esxi-02.corp.local",
     "os": "Windows Server 2008 R2", "cpus": 4, "mem_gb": 8, "disk_gb": 120, "nics": 2, "state": "poweredOn"},
    {"name": "test-server-01", "uuid": "vm-005", "host": "esxi-03.corp.local",
     "os": "Windows Server 2022", "cpus": 2, "mem_gb": 4,  "disk_gb": 60,  "nics": 1, "state": "poweredOff"},
]


# ─── Assessment Logic ─────────────────────────────────────────────────────────

class MigrationAssessor:
    # AWS EBS gp3 max volume: 16 TB
    MAX_EBS_GB = 16_000
    # AWS EC2 supports Windows 2008 R2 SP1 and later
    SUPPORTED_OS = [
        "windows server 2008", "windows server 2012", "windows server 2016",
        "windows server 2019", "windows server 2022", "windows server 2025",
    ]

    def assess_cpu(self, vm: dict) -> ReadinessFactor:
        cpus = vm["cpus"]
        if cpus <= 32:
            return ReadinessFactor("CPU Compatibility", 100, "READY",
                                   f"{cpus} vCPUs — within AWS EC2 limits")
        elif cpus <= 64:
            return ReadinessFactor("CPU Compatibility", 70, "WARN",
                                   f"{cpus} vCPUs — requires large instance type",
                                   "Use c6i.16xlarge or larger")
        else:
            return ReadinessFactor("CPU Compatibility", 30, "BLOCKED",
                                   f"{cpus} vCPUs exceeds standard EC2 limits",
                                   "Split workload across multiple instances")

    def assess_memory(self, vm: dict) -> ReadinessFactor:
        mem_gb = vm["mem_gb"]
        if mem_gb <= 192:
            return ReadinessFactor("Memory Compatibility", 100, "READY",
                                   f"{mem_gb} GB RAM — standard EC2 instance range")
        elif mem_gb <= 384:
            return ReadinessFactor("Memory Compatibility", 80, "WARN",
                                   f"{mem_gb} GB RAM — requires memory-optimised instance",
                                   "Use r6i.48xlarge or u-type instances")
        else:
            return ReadinessFactor("Memory Compatibility", 40, "BLOCKED",
                                   f"{mem_gb} GB RAM exceeds standard EC2 limits",
                                   "Consider AWS Dedicated Host or instance splitting")

    def assess_storage(self, vm: dict) -> ReadinessFactor:
        disk_gb = vm["disk_gb"]
        if disk_gb <= 2000:
            return ReadinessFactor("Storage Compatibility", 100, "READY",
                                   f"{disk_gb} GB disk — maps to gp3 EBS volume")
        elif disk_gb <= self.MAX_EBS_GB:
            return ReadinessFactor("Storage Compatibility", 80, "WARN",
                                   f"{disk_gb} GB — large EBS volume, monitor I/O latency",
                                   "Consider io2 Block Express for high throughput")
        else:
            return ReadinessFactor("Storage Compatibility", 20, "BLOCKED",
                                   f"{disk_gb} GB exceeds 16 TB EBS limit",
                                   "Split across multiple EBS volumes or use EFS/S3")

    def assess_network(self, vm: dict) -> ReadinessFactor:
        nics = vm["nics"]
        if nics <= 4:
            return ReadinessFactor("Network Compatibility", 100, "READY",
                                   f"{nics} NIC(s) — maps to ENI(s) in VPC")
        elif nics <= 8:
            return ReadinessFactor("Network Compatibility", 70, "WARN",
                                   f"{nics} NICs — requires review of ENI limits per instance type",
                                   "Verify target instance ENI limit")
        else:
            return ReadinessFactor("Network Compatibility", 30, "BLOCKED",
                                   f"{nics} NICs — exceeds typical EC2 ENI limit",
                                   "Consolidate network interfaces before migration")

    def assess_os(self, vm: dict) -> ReadinessFactor:
        os_name = vm["os"].lower()
        supported = any(s in os_name for s in self.SUPPORTED_OS)
        eol = "2008" in os_name or "2003" in os_name

        if eol:
            return ReadinessFactor("OS Support", 30, "WARN",
                                   f"{vm['os']} — End-of-life OS, limited AWS support",
                                   "Upgrade to Windows Server 2022/2025 before or after migration")
        elif supported:
            return ReadinessFactor("OS Support", 100, "READY",
                                   f"{vm['os']} — fully supported on AWS EC2")
        else:
            return ReadinessFactor("OS Support", 50, "WARN",
                                   f"{vm['os']} — compatibility requires verification",
                                   "Verify OS support in AWS Marketplace")

    def assess_power_state(self, vm: dict) -> ReadinessFactor:
        state = vm["state"]
        if state == "poweredOn":
            return ReadinessFactor("Power State", 100, "READY",
                                   "VM is running — eligible for live migration with CloudEndure/MGN")
        elif state == "poweredOff":
            return ReadinessFactor("Power State", 85, "READY",
                                   "VM is off — can be migrated from snapshot/export",
                                   "Use AWS Server Migration Service (SMS) for offline migration")
        else:
            return ReadinessFactor("Power State", 50, "WARN",
                                   f"VM state: {state} — resolve before migration")

    def recommend_ec2_type(self, vm: dict) -> tuple:
        """Suggest the smallest EC2 instance type that meets CPU/RAM requirements."""
        for instance in EC2_SIZING:
            if instance["vcpu"] >= vm["cpus"] and instance["mem_gb"] >= vm["mem_gb"]:
                return instance["type"], instance["cost_usd"]
        last = EC2_SIZING[-1]
        return last["type"] + " (or larger)", last["cost_usd"]

    def assess_vm(self, vm: dict) -> VMAssessment:
        factors = [
            self.assess_cpu(vm),
            self.assess_memory(vm),
            self.assess_storage(vm),
            self.assess_network(vm),
            self.assess_os(vm),
            self.assess_power_state(vm),
        ]

        # Score = average of all factor scores
        overall_score = round(sum(f.score for f in factors) / len(factors))
        blocked = any(f.status == "BLOCKED" for f in factors)
        migration_ready = overall_score >= 65 and not blocked

        ec2_type, cost = self.recommend_ec2_type(vm)

        return VMAssessment(
            vm_name=vm["name"],
            vm_uuid=vm["uuid"],
            host=vm["host"],
            os_type=vm["os"],
            num_cpus=vm["cpus"],
            memory_gb=vm["mem_gb"],
            disk_gb=vm["disk_gb"],
            network_adapters=vm["nics"],
            power_state=vm["state"],
            factors=factors,
            overall_score=overall_score,
            migration_ready=migration_ready,
            recommended_ec2_type=ec2_type,
            estimated_monthly_cost_usd=cost,
            notes="Assessed via migration_assessment.py — POC"
        )

    def run_assessment(self, vms: list, vcenter: str) -> AssessmentReport:
        report = AssessmentReport(
            vcenter=vcenter,
            timestamp=datetime.datetime.utcnow().isoformat() + "Z",
            total_vms=len(vms)
        )

        for vm in vms:
            assessment = self.assess_vm(vm)
            report.assessments.append(assessment)
            if assessment.migration_ready:
                report.ready_count += 1
            else:
                blocked = any(f.status == "BLOCKED" for f in assessment.factors)
                if blocked:
                    report.blocked_count += 1
                else:
                    report.warn_count += 1

        ready_pct = round(report.ready_count / report.total_vms * 100) if report.total_vms > 0 else 0
        report.summary_notes = (
            f"{report.ready_count}/{report.total_vms} VMs ({ready_pct}%) ready for migration. "
            f"{report.blocked_count} blocked, {report.warn_count} require attention."
        )
        return report


# ─── Reporter ─────────────────────────────────────────────────────────────────

def print_report(report: AssessmentReport, json_output: bool = False):
    if json_output:
        print(json.dumps(asdict(report), indent=2))
        return

    w = 80
    print("\n" + "=" * w)
    print(f"  MIGRATION READINESS ASSESSMENT — {report.vcenter}")
    print(f"  Generated: {report.timestamp}")
    print(f"  {report.summary_notes}")
    print("=" * w)

    for a in report.assessments:
        ready_icon = "READY" if a.migration_ready else "NOT READY"
        print(f"\n  VM: {a.vm_name} [{ready_icon}] Score: {a.overall_score}/100")
        print(f"  OS: {a.os_type} | CPUs: {a.num_cpus} | RAM: {a.memory_gb} GB | Disk: {a.disk_gb} GB")
        print(f"  Recommended EC2: {a.recommended_ec2_type} (~${a.estimated_monthly_cost_usd:.0f}/mo)")
        print(f"  Factors:")
        for f in a.factors:
            icon = "OK" if f.status == "READY" else ("WN" if f.status == "WARN" else "!!")
            print(f"    [{icon}] {f.name}: {f.notes}")
            if f.recommended_action:
                print(f"         Action: {f.recommended_action}")

    print("\n" + "=" * w)
    print(f"  TOTALS: Ready={report.ready_count} | Warn={report.warn_count} | Blocked={report.blocked_count}")
    print("=" * w)


def save_report(report: AssessmentReport, path: str):
    os.makedirs(os.path.dirname(path) if os.path.dirname(path) else ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(asdict(report), f, indent=2)
    print(f"Report saved: {path}")


# ─── Main ─────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="VMware to AWS Migration Readiness Assessor")
    parser.add_argument("--vcenter", default="vcenter.corp.local")
    parser.add_argument("--demo", action="store_true", help="Use simulated VM inventory")
    parser.add_argument("--json-output", action="store_true")
    parser.add_argument("--output", default="", help="Save JSON report to file")
    args = parser.parse_args()

    assessor = MigrationAssessor()

    if args.demo:
        vms = DEMO_VMS
    else:
        print(f"Connecting to vCenter: {args.vcenter}...")
        print("Note: Real vCenter connection requires pyVmomi. Using demo data.")
        vms = DEMO_VMS

    report = assessor.run_assessment(vms, args.vcenter)
    print_report(report, json_output=args.json_output)

    if args.output:
        save_report(report, args.output)

    return 0 if report.ready_count > 0 else 1


if __name__ == "__main__":
    sys.exit(main())
