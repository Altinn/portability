output "service_id" {
  value = upcloud_managed_database_postgresql.poc.id
}

output "host" {
  value = upcloud_managed_database_postgresql.poc.service_host
}

output "port" {
  value = upcloud_managed_database_postgresql.poc.service_port
}
