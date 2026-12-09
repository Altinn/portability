# Phase 2A: networking only. Change through a reviewed commit for later stages.
name_prefix           = "altinn-corr-internal-poc"
zone                  = "fi-hel1"
network_cidr          = "10.20.0.0/24"
enable_postgresql     = true
enable_kubernetes     = true
enable_object_storage = true
enable_valkey         = false

# Confirm plans and quota in the workspace before enabling these services.
postgresql_version     = "17"
postgresql_compute     = "rdb.standard.2CPU-8GB"
postgresql_node_count  = 1
postgresql_storage_gib = 20
postgresql_backups     = "regular"

kubernetes_cluster_plan = "dev-md"
kubernetes_node_plan    = "PREMIUM-2xCPU-4GB"
kubernetes_node_count   = 2
# Empty denies external control-plane access. Set approved admin/runner CIDRs
# before performing kubectl operations; do not default to 0.0.0.0/0.
kubernetes_control_plane_cidrs = []

valkey_plan = "1x1xCPU-2GB"
