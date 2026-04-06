# opus-aws-cloud-hybrid-migration-poc

## AWS Hybrid Cloud Migration Platform

End-to-end hybrid cloud migration toolkit demonstrating lift-and-shift from on-premises
VMware/vSphere to AWS, including EC2 Windows Server provisioning, IAM security hardening,
hybrid health monitoring, and automated CI/CD via GitHub Actions.

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                    AWS Hybrid Cloud Migration Platform                       │
│                                                                              │
│  On-Premises (VMware)          │          AWS Cloud (Target)                 │
│  ─────────────────────         │          ──────────────────                 │
│  ┌──────────────────────┐      │      ┌──────────────────────────────────┐   │
│  │  migration_          │      │      │  VPC + Subnets + Security Groups  │   │
│  │  assessment.py       │──────┼─────▶│  EC2 Windows Server 2025 (EBS)   │   │
│  │  (VM readiness scan) │      │      │  IAM Roles + Instance Profiles   │   │
│  └──────────────────────┘      │      └──────────────────┬───────────────┘   │
│                                │                         │                   │
│  ┌──────────────────────┐      │      ┌──────────────────▼───────────────┐   │
│  │  ec2_windows_setup   │      │      │  EC2 Post-Provision Setup        │   │
│  │  .py                 │      │      │  (domain join sim, patch base)   │   │
│  └──────────────────────┘      │      └──────────────────────────────────┘   │
│                                │                                              │
│  ┌────────────────────────────────────────────────────────────────────────┐  │
│  │                    hybrid_health.py (On-prem + AWS monitoring)         │  │
│  └────────────────────────────────────────────────────────────────────────┘  │
│                                                                              │
│  ┌────────────────────────────────────────────────────────────────────────┐  │
│  │        GitHub Actions → Terraform Plan/Apply (CI/CD)                   │  │
│  └────────────────────────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────────────────────┘
```

### Components

| Component | Technology | Purpose |
|-----------|------------|---------|
| `scripts/migration_assessment.py` | Python 3.10+ | Assess on-prem VMware VMs for AWS cloud readiness |
| `scripts/ec2_windows_setup.py` | Python 3.10+ + boto3 | Post-provision Windows Server EC2 setup |
| `scripts/hybrid_health.py` | Python 3.10+ | Monitor hybrid environment (on-prem + AWS) |
| `terraform/main.tf` | Terraform 1.6+ + AWS provider | VPC, EC2 Windows, EBS, IAM, Security Groups |
| `.github/workflows/terraform.yml` | GitHub Actions | CI/CD pipeline for Terraform plan/apply |
| `tests/test_hybrid_migration.py` | pytest | 35+ automated tests |

---

## Prerequisites

### Python
```bash
pip install -r requirements.txt
```

### Terraform
- Terraform >= 1.6.0
- AWS CLI configured: `aws configure`
- IAM permissions: EC2, VPC, IAM, EBS

### GitHub Actions
- Add AWS credentials as GitHub Secrets:
  - `AWS_ACCESS_KEY_ID`
  - `AWS_SECRET_ACCESS_KEY`
  - `AWS_REGION` (e.g., `eu-west-2`)

---

## Setup

### 1. Clone the repository
```bash
git clone https://github.com/saikirangvariganti/opus-aws-cloud-hybrid-migration-poc.git
cd opus-aws-cloud-hybrid-migration-poc
```

### 2. Install Python dependencies
```bash
pip install -r requirements.txt
```

### 3. Deploy infrastructure
```bash
cd terraform
terraform init
terraform plan -var="region=eu-west-2"
terraform apply -var="region=eu-west-2"
```

---

## Usage

### Assess on-premises VMs for migration readiness
```bash
python scripts/migration_assessment.py \
  --vcenter vcenter.corp.local \
  --output migration_report.json
```

### Set up a newly provisioned EC2 Windows Server
```bash
python scripts/ec2_windows_setup.py \
  --instance-id i-0123456789abcdef0 \
  --region eu-west-2 \
  --domain-name corp.local
```

### Monitor hybrid environment health
```bash
python scripts/hybrid_health.py \
  --aws-region eu-west-2 \
  --vcenter vcenter.corp.local \
  --json-output
```

---

## CI/CD Pipeline

The GitHub Actions workflow (`.github/workflows/terraform.yml`) runs on every pull request:

1. **Terraform Format** — validates HCL formatting
2. **Terraform Init** — initialises providers
3. **Terraform Validate** — validates configuration
4. **Terraform Plan** — shows planned changes (PR comment)
5. **Terraform Apply** — deploys on merge to `main`

---

## Running Tests

```bash
pytest tests/ -v --tb=short
```

Expected: **35+ tests passing**

---

## Key Capabilities Demonstrated

- **Migration readiness scoring** — CPU, memory, storage, network assessment per VM
- **AWS infrastructure automation** — VPC, EC2, EBS, IAM via Terraform
- **Windows Server post-provisioning** — automated domain join simulation, patch baseline
- **Hybrid health monitoring** — real-time status of both on-prem and AWS workloads
- **GitOps workflow** — GitHub Actions-driven Terraform deployments with PR reviews

---

## Author

Sai Kiran Goud Variganti
GitHub: [saikirangvariganti](https://github.com/saikirangvariganti)
