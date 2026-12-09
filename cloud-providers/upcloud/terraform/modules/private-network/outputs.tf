output "network_id" {
  value      = upcloud_network.poc.id
  depends_on = [upcloud_gateway.nat]
}

output "router_id" {
  value = upcloud_router.poc.id
}
