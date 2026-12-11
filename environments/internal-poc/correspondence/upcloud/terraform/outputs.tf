output "private_network_id" {
  value = module.network.network_id
}

output "router_id" {
  value = module.network.router_id
}

output "postgresql_id" {
  value = try(module.postgresql[0].service_id, null)
}

output "postgresql_host" {
  value = try(module.postgresql[0].host, null)
}

output "postgresql_port" {
  value = try(module.postgresql[0].port, null)
}

output "kubernetes_cluster_id" {
  value = try(module.kubernetes_cluster[0].cluster_id, null)
}

output "valkey_id" {
  value = try(module.valkey[0].service_id, null)
}
