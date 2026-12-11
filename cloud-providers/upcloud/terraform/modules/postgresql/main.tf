resource "upcloud_managed_database_postgresql" "poc" {
  name             = var.name
  title            = var.name
  zone             = var.zone
  plan_compute     = var.compute
  plan_node_count  = var.node_count
  plan_storage_gib = var.storage_gib
  plan_backups     = var.backups

  network {
    name   = "poc-private"
    family = "IPv4"
    type   = "private"
    uuid   = var.network_id
  }

  properties {
    version                             = var.postgresql_version
    public_access                       = false
    automatic_utility_network_ip_filter = false
    ip_filter                           = [var.network_cidr]
  }
}

resource "upcloud_managed_database_logical_database" "correspondence" {
  service = upcloud_managed_database_postgresql.poc.id
  name    = "correspondence"
}
