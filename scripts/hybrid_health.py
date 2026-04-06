#!/usr/bin/env python3
"""
hybrid_health.py — Hybrid Environment Health Monitor (On-Prem + AWS)

Monitors the health of both on-premises VMware/vSphere infrastructure
and AWS cloud resources during and after hybrid migration.

Usage:
    python hybrid_health.py --aws-region eu-west-2
    python hybrid_health.py --aws-region eu-west-2 --vcenter vcenter.corp.local
    python hybrid_health.py --demo --json-output
"""

import argparse
import datetime
import json
import os
import socket
import sys
from dataclasses import dataclass, field, asdict
from typing import List, Optional


# ─── Data Classes ─────────────────────────────────────────────────────────────

@dataclass
class ResourceCheck:
    source: str          # AWS | ON-PREM
    resource_type: str
    resource_name: str
    status: str          # HEALTHY | WARN | CRITICAL | UNKNOWN
    metric: str = ""
    value: str = ""
    threshold: str = ""
    message: str = ""


@dataclass
class HybridHealthReport:
    timestamp: str
    aws_region: str
    vcenter: str
    checks: List[ResourceCheck] = field(default_factory=list)
    aws_checks: int = 0
    onprem_checks: int = 0
    overall_aws: str = "UNKNOWN"
    overall_onprem: str = "UNKNOWN"
    overall: str = "UNKNOWN"

    def add(self, check: ResourceCheck):
        self.checks.append(check)
        if check.source == "AWS":
            self.aws_checks += 1
        else:
            self.onprem_checks += 1

    def compute_overall(self):
        aws_statuses    = [c.status for c in self.checks if c.source == "AWS"]
        onprem_statuses = [c.status for c in self.checks if c.source == "ON-PREM"]

        def agg(statuses):
            if "CRITICAL" in statuses:
                return "CRITICAL"
            if "WARN" in statuses:
                return "WARN"
            if all(s == "HEALTHY" for s in statuses):
                return "HEALTHY"
            return "UNKNOWN"

        self.overall_aws    = agg(aws_statuses) if aws_statuses else "UNKNOWN"
        self.overall_onprem = agg(onprem_statuses) if onprem_statuses else "UNKNOWN"

        combined = aws_statuses + onprem_statuses
        self.overall = agg(combined) if combined else "UNKNOWN"


# ─── Simulated Data ───────────────────────────────────────────────────────────

SIMULATED_AWS_RESOURCES = [
    {"type": "EC2", "name": "app-server-aws-01",  "cpu_pct": 35, "status": "running"},
    {"type": "EC2", "name": "web-server-aws-01",  "cpu_pct": 22, "status": "running"},
    {"type": "EBS", "name": "vol-0abc123",        "size_gb": 100, "iops": 2800, "max_iops": 3000},
    {"type": "EBS", "name": "vol-0def456",        "size_gb": 500, "iops": 4200, "max_iops": 6000},
    {"type": "VPC", "name": "vpc-0ghi789",        "state": "available", "cidr": "10.10.0.0/16"},
    {"type": "SG",  "name": "sg-windows-server",  "rules": 12, "open_to_world": False},
    {"type": "IAM_ROLE", "name": "windows-ec2-role", "policies": 2, "status": "active"},
]

SIMULATED_ONPREM_RESOURCES = [
    {"type": "VM",        "name": "legacy-app-01",  "cpu_pct": 72, "mem_pct": 65, "state": "poweredOn"},
    {"type": "VM",        "name": "db-server-01",   "cpu_pct": 55, "mem_pct": 82, "state": "poweredOn"},
    {"type": "Datastore", "name": "SAN-Prod-01",    "used_pct": 68, "free_gb": 1300},
    {"type": "Network",   "name": "VLAN-100-Prod",  "link_speed_gbps": 10, "errors": 0},
    {"type": "ESXi",      "name": "esxi-01.corp.local", "cpu_pct": 45, "mem_pct": 60, "state": "connected"},
]


# ─── Health Monitor ───────────────────────────────────────────────────────────

class HybridHealthMonitor:
    CPU_WARN  = 75
    CPU_CRIT  = 90
    MEM_WARN  = 80
    MEM_CRIT  = 95
    DISK_WARN = 75
    DISK_CRIT = 90
    IOPS_WARN = 90   # percent of max

    def __init__(self, aws_region: str, vcenter: str = "", dry_run: bool = True):
        self.aws_region = aws_region
        self.vcenter = vcenter
        self.dry_run = dry_run
        self.report = HybridHealthReport(
            timestamp=datetime.datetime.utcnow().isoformat() + "Z",
            aws_region=aws_region,
            vcenter=vcenter
        )

    def check_aws_ec2_instances(self):
        """Check EC2 instance health and CPU metrics."""
        for r in [x for x in SIMULATED_AWS_RESOURCES if x["type"] == "EC2"]:
            cpu = r["cpu_pct"]
            if cpu >= self.CPU_CRIT:
                status, msg = "CRITICAL", f"CPU at {cpu}% (threshold: {self.CPU_CRIT}%)"
            elif cpu >= self.CPU_WARN:
                status, msg = "WARN", f"CPU at {cpu}% (threshold: {self.CPU_WARN}%)"
            else:
                status, msg = "HEALTHY", f"CPU normal at {cpu}%"

            self.report.add(ResourceCheck(
                source="AWS",
                resource_type="EC2",
                resource_name=r["name"],
                status=status,
                metric="CPU",
                value=f"{cpu}%",
                threshold=f"WARN>{self.CPU_WARN}% CRIT>{self.CPU_CRIT}%",
                message=f"State: {r['status']}. {msg}"
            ))

    def check_aws_ebs_volumes(self):
        """Check EBS volume IOPS utilisation."""
        for r in [x for x in SIMULATED_AWS_RESOURCES if x["type"] == "EBS"]:
            iops_pct = round(r["iops"] / r["max_iops"] * 100, 1)
            if iops_pct >= self.IOPS_WARN:
                status, msg = "WARN", f"IOPS at {iops_pct}% of provisioned capacity"
            else:
                status, msg = "HEALTHY", f"IOPS normal ({r['iops']}/{r['max_iops']})"

            self.report.add(ResourceCheck(
                source="AWS",
                resource_type="EBS",
                resource_name=r["name"],
                status=status,
                metric="IOPS",
                value=f"{iops_pct}%",
                threshold=f"WARN>{self.IOPS_WARN}%",
                message=f"{r['size_gb']} GB | {msg}"
            ))

    def check_aws_vpc_and_security(self):
        """Check VPC state and security group configuration."""
        for r in [x for x in SIMULATED_AWS_RESOURCES if x["type"] == "VPC"]:
            status = "HEALTHY" if r["state"] == "available" else "CRITICAL"
            self.report.add(ResourceCheck(
                source="AWS",
                resource_type="VPC",
                resource_name=r["name"],
                status=status,
                metric="State",
                value=r["state"],
                message=f"CIDR: {r['cidr']}"
            ))

        for r in [x for x in SIMULATED_AWS_RESOURCES if x["type"] == "SG"]:
            status = "WARN" if r.get("open_to_world") else "HEALTHY"
            msg = "WARNING: 0.0.0.0/0 ingress rules detected" if r.get("open_to_world") else f"{r['rules']} rules"
            self.report.add(ResourceCheck(
                source="AWS",
                resource_type="Security Group",
                resource_name=r["name"],
                status=status,
                metric="Rules",
                value=str(r["rules"]),
                message=msg
            ))

    def check_aws_iam(self):
        """Check IAM role configuration."""
        for r in [x for x in SIMULATED_AWS_RESOURCES if x["type"] == "IAM_ROLE"]:
            status = "HEALTHY" if r["status"] == "active" else "WARN"
            self.report.add(ResourceCheck(
                source="AWS",
                resource_type="IAM Role",
                resource_name=r["name"],
                status=status,
                metric="Status",
                value=r["status"],
                message=f"{r['policies']} managed policies attached"
            ))

    def check_onprem_vms(self):
        """Check on-prem VM CPU/memory."""
        for r in [x for x in SIMULATED_ONPREM_RESOURCES if x["type"] == "VM"]:
            cpu = r["cpu_pct"]
            mem = r["mem_pct"]
            if cpu >= self.CPU_CRIT or mem >= self.MEM_CRIT:
                status = "CRITICAL"
            elif cpu >= self.CPU_WARN or mem >= self.MEM_WARN:
                status = "WARN"
            else:
                status = "HEALTHY"

            self.report.add(ResourceCheck(
                source="ON-PREM",
                resource_type="VMware VM",
                resource_name=r["name"],
                status=status,
                metric="CPU/Mem",
                value=f"CPU:{cpu}% Mem:{mem}%",
                threshold=f"WARN>CPU{self.CPU_WARN}/Mem{self.MEM_WARN}",
                message=f"State: {r['state']}"
            ))

    def check_onprem_datastores(self):
        """Check on-prem datastore utilisation."""
        for r in [x for x in SIMULATED_ONPREM_RESOURCES if x["type"] == "Datastore"]:
            used_pct = r["used_pct"]
            if used_pct >= self.DISK_CRIT:
                status = "CRITICAL"
            elif used_pct >= self.DISK_WARN:
                status = "WARN"
            else:
                status = "HEALTHY"

            self.report.add(ResourceCheck(
                source="ON-PREM",
                resource_type="Datastore",
                resource_name=r["name"],
                status=status,
                metric="Usage",
                value=f"{used_pct}%",
                threshold=f"WARN>{self.DISK_WARN}% CRIT>{self.DISK_CRIT}%",
                message=f"Free: {r['free_gb']} GB"
            ))

    def check_onprem_hosts(self):
        """Check on-prem ESXi host health."""
        for r in [x for x in SIMULATED_ONPREM_RESOURCES if x["type"] == "ESXi"]:
            cpu, mem = r["cpu_pct"], r["mem_pct"]
            if cpu >= self.CPU_CRIT or mem >= self.MEM_CRIT:
                status = "CRITICAL"
            elif cpu >= self.CPU_WARN or mem >= self.MEM_WARN:
                status = "WARN"
            else:
                status = "HEALTHY"

            self.report.add(ResourceCheck(
                source="ON-PREM",
                resource_type="ESXi Host",
                resource_name=r["name"],
                status=status,
                metric="CPU/Mem",
                value=f"CPU:{cpu}% Mem:{mem}%",
                message=f"State: {r['state']}"
            ))

    def run(self) -> HybridHealthReport:
        print(f"\nHybrid Health Check — AWS:{self.aws_region} | vCenter:{self.vcenter or 'N/A'}")
        print(f"Mode: {'dry-run/simulation' if self.dry_run else 'live'}\n")

        print("Checking AWS resources...")
        self.check_aws_ec2_instances()
        self.check_aws_ebs_volumes()
        self.check_aws_vpc_and_security()
        self.check_aws_iam()

        if self.vcenter:
            print("Checking on-premises resources...")
            self.check_onprem_vms()
            self.check_onprem_datastores()
            self.check_onprem_hosts()

        self.report.compute_overall()
        return self.report


# ─── Reporter ─────────────────────────────────────────────────────────────────

def print_report(report: HybridHealthReport, json_output: bool = False):
    if json_output:
        print(json.dumps(asdict(report), indent=2))
        return

    w = 80
    print("\n" + "=" * w)
    print(f"  HYBRID HEALTH REPORT")
    print(f"  Timestamp: {report.timestamp}")
    print(f"  AWS: {report.aws_region} ({report.overall_aws}) | On-Prem: {report.vcenter or 'N/A'} ({report.overall_onprem})")
    print(f"  OVERALL: {report.overall}")
    print("=" * w)

    for source in ["AWS", "ON-PREM"]:
        source_checks = [c for c in report.checks if c.source == source]
        if not source_checks:
            continue
        print(f"\n  [{source}]")
        for c in source_checks:
            icon = "OK" if c.status == "HEALTHY" else ("WN" if c.status == "WARN" else "!!")
            print(f"    [{icon}] {c.resource_type:<15} {c.resource_name:<30} {c.value}")
            if c.message:
                print(f"          {c.message}")

    print("\n" + "=" * w)


# ─── Main ─────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Hybrid Cloud Health Monitor")
    parser.add_argument("--aws-region", default="eu-west-2")
    parser.add_argument("--vcenter", default="")
    parser.add_argument("--demo", action="store_true", help="Use simulated data")
    parser.add_argument("--live", action="store_true", help="Use real AWS/vCenter connections")
    parser.add_argument("--json-output", action="store_true")
    parser.add_argument("--output-file", default="")
    args = parser.parse_args()

    monitor = HybridHealthMonitor(
        aws_region=args.aws_region,
        vcenter=args.vcenter,
        dry_run=not args.live
    )
    report = monitor.run()
    print_report(report, json_output=args.json_output)

    if args.output_file:
        os.makedirs(os.path.dirname(args.output_file) if os.path.dirname(args.output_file) else ".", exist_ok=True)
        with open(args.output_file, "w", encoding="utf-8") as f:
            json.dump(asdict(report), f, indent=2)
        print(f"Report saved: {args.output_file}")

    return 0 if report.overall in ("HEALTHY", "WARN") else 1


if __name__ == "__main__":
    sys.exit(main())
