resource "upcloud_managed_database_valkey" "poc" {
  name  = var.name
  title = var.name
  zone  = var.zone
  plan  = var.plan

  network {
    name   = "poc-private"
    family = "IPv4"
    type   = "private"
    uuid   = var.network_id
  }

  properties {
    public_access                       = false
    automatic_utility_network_ip_filter = false
    ip_filter                           = [var.network_cidr]
  }
}
