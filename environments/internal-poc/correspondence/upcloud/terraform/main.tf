module "network" {
  source     = "../../../../../cloud-providers/upcloud/terraform/modules/private-network"
  name       = var.name_prefix
  zone       = var.zone
  cidr       = var.network_cidr
  enable_nat = var.enable_kubernetes
}

module "postgresql" {
  count              = var.enable_postgresql ? 1 : 0
  source             = "../../../../../cloud-providers/upcloud/terraform/modules/postgresql"
  name               = "${var.name_prefix}-postgres"
  zone               = var.zone
  network_id         = module.network.network_id
  network_cidr       = var.network_cidr
  compute            = var.postgresql_compute
  node_count         = var.postgresql_node_count
  storage_gib        = var.postgresql_storage_gib
  backups            = var.postgresql_backups
  postgresql_version = var.postgresql_version
}

module "kubernetes_cluster" {
  count               = var.enable_kubernetes ? 1 : 0
  source              = "../../../../../cloud-providers/upcloud/terraform/modules/kubernetes-cluster"
  name                = "${var.name_prefix}-k8s"
  zone                = var.zone
  network_id          = module.network.network_id
  cluster_plan        = var.kubernetes_cluster_plan
  node_plan           = var.kubernetes_node_plan
  node_count          = var.kubernetes_node_count
  control_plane_cidrs = var.kubernetes_control_plane_cidrs
  kubernetes_version  = var.kubernetes_version
}

module "valkey" {
  count        = var.enable_valkey ? 1 : 0
  source       = "../../../../../cloud-providers/upcloud/terraform/modules/valkey"
  name         = "${var.name_prefix}-valkey"
  zone         = var.zone
  network_id   = module.network.network_id
  network_cidr = var.network_cidr
  plan         = var.valkey_plan
}
