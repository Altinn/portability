resource "upcloud_kubernetes_cluster" "poc" {
  name                    = var.name
  zone                    = var.zone
  network                 = var.network_id
  plan                    = var.cluster_plan
  private_node_groups     = true
  control_plane_ip_filter = var.control_plane_cidrs
  storage_encryption      = "data-at-rest"
  version                 = var.kubernetes_version
}

resource "upcloud_kubernetes_node_group" "work" {
  name          = "workpool"
  cluster       = upcloud_kubernetes_cluster.poc.id
  plan          = var.node_plan
  node_count    = var.node_count
  anti_affinity = true
  ssh_keys      = []
}
