# Altinn Correspondence — UpCloud internal PoC

## Phase 2: infrastructure foundation

Phase 1 (GitHub Actions authentication, S3 backend read/write/delete, Terraform bootstrap and bucket versioning) was verified by the operator. This change adds the provider-specific infrastructure; it does not yet deploy the Correspondence application.

### Prerequisites

- Existing GitHub environment `upcloud-poc` and existing secrets `UPCLOUD_TOKEN`, `UPCLOUD_S3_ACCESS_KEY`, `UPCLOUD_S3_SECRET_KEY`.
- Existing variables `UPCLOUD_S3_ENDPOINT`, `UPCLOUD_TFSTATE_BUCKET`, `UPCLOUD_S3_REGION`.
- Private state bucket with versioning enabled and storage service termination protection. Verify simultaneous lock contention separately. The backend storage is not managed by this root and must survive destroy.
- Confirm available plans, zone quotas, prices and non-overlapping network CIDR. The proposed zone is `fi-hel1`; the existing S3 backend region is independent.
- Restrict GitHub environment deployment branches/reviewers to authorized operators. Terraform state can contain service-generated passwords; restrict state access. Do not publish saved plans or raw state.

### Run first plan

Copy the changes into a new branch of the existing repository and review them. The workflow must exist on the default branch to appear in the manual Actions UI (use a reviewed merge if needed). Select **Actions → UpCloud Terraform → Run workflow**, select the desired branch and `plan`, and leave confirmation empty.

Expected initial plan on a fresh state: **2 to add, 0 to change, 0 to destroy** (SDN router and network). No PostgreSQL, Kubernetes, NAT Gateway or Valkey yet. The plan can write a temporary lock object but does not create infrastructure. Actual plan output is authoritative.

State key: `correspondence/poc/terraform.tfstate` (not the bootstrap-test state). Terraform version 1.14.6 is the same as the successful UpCloud bootstrap; existing root `.terraform-version` is intentionally not changed because Scaleway uses 1.13.5. The existing provider constraint is retained. Generate and review `.terraform.lock.hcl` using `terraform init -backend=false` in this directory and commit it after successful validation; no fabricated lock file is supplied.

After reviewing the plan, run `apply` on the same reviewed commit with confirmation `altinn-corr-internal-poc`. A new plan is generated and applied within that run; it is not the saved plan from the earlier run. Any deletion/replacement is blocked during normal apply. Set required reviewers on `upcloud-poc` as appropriate. Verify another plan shows no changes.

### Stage configuration

Edit the committed non-secret `terraform.tfvars` through a reviewed commit, preserving already-enabled services:

| Stage | enable_postgresql | enable_kubernetes | enable_valkey | Expected additional resources |
| --- | --- | --- | --- | --- |
| 2A | false | false | false | Router, network |
| 2B | true | false | false | PostgreSQL service, logical database `correspondence` |
| 2C | true | true | false | NAT Gateway, UKS cluster, node group (2 workers) |
| Optional | true | true | true | Valkey (only if confirmed necessary) |

PostgreSQL and Valkey public access and automatic Utility-network access are disabled. They attach to the SDN network. Verify actual TLS DNS, network reachability and permissions from a pod; a plan does not prove connectivity. Kubernetes has private nodes and requires the NAT gateway for outbound internet access. Its API allowlist defaults to empty (deny all external sources). Set approved CIDRs for administration before application deployment. GitHub-hosted runner IPs are dynamic; do not assume the runner can reach Kubernetes just because the UpCloud API works.

The proposed PostgreSQL 17 plan is one node, 2 CPU / 8 GB, 20 GiB, regular backups. The cluster plan and node sizing are PoC proposals, not verified workspace capacity. These services may incur ongoing charges even when idle. Valkey stays disabled by default.

### Destroy

Select `destroy` and enter `altinn-corr-internal-poc`. This destroys resources in the PoC state, including PostgreSQL data when enabled. Review and back up data first. It does not delete state storage or bootstrap state. The workflow serializes operations against this state. Do not manually remove the lock unless its owner is confirmed gone. Use the portal to ensure no billable resources remain after destroy.

### Remaining application work

- Separate application attachment storage and scoped credentials (never reuse state credentials for the app).
- Verify the actual Correspondence container image and registry access. Existing Scaleway image references and `ASPNETCORE_ENVIRONMENT=ScalewayPoc` must not be assumed portable. Inspect the application configuration, S3 adapter and required Altinn/Maskinporten secrets.
- The existing `tools/connectivity-probe/app.py` requires Redis unconditionally; adapt it to allow optional cache before using it on UpCloud.
- The existing `tools/postgresql-bootstrap/app.py` is Scaleway-specific: it uses database `rdb` and platform-protected HTTP invocation. For UpCloud, verify supported extensions (`uuid-ossp`, `hstore`, `pg_stat_statements`, `pgaudit`, `pg_cron`), correct admin database and least-privileged roles; run the adapted bootstrap privately from a Kubernetes Job. Do not expose the existing bootstrap endpoint publicly.
- Reuse provider-independent Kubernetes application logic after reviewing its registry, secrets, health check and ingress assumptions. Deploy a smoke test first, then a private connectivity probe and finally Correspondence. TLS, ingress and end-to-end acceptance remain pending.

### References

- https://upcloud.com/docs/guides/deploy-managed-kubernetes-cluster-private-node-groups-nat-gateway-terraform/
- https://upcloud.com/docs/guides/get-started-managed-postgresql/
- https://registry.terraform.io/providers/UpCloudLtd/upcloud/latest/docs/resources/managed_database_postgresql
- https://registry.terraform.io/providers/UpCloudLtd/upcloud/latest/docs/resources/managed_database_logical_database
- https://registry.terraform.io/providers/UpCloudLtd/upcloud/latest/docs/resources/managed_database_valkey

### Validation status

Local checks: repository preservation, module paths, YAML parsing and shell syntax, workflow confirmation and backend generation using mocked CLI. Terraform binary/provider registry were unavailable in the preparation environment; `terraform init`, `validate`, live plan and apply must be executed in GitHub Actions before this code is considered validated. No live resources were created by preparing this package.
