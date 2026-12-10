output "cluster_id" {
  value = var.cluster_id
}
output "application_mode" {
  value = var.application_mode
}
output "namespace" {
  value = module.application.namespace
}
output "internal_url" {
  value = module.application.internal_url
}
