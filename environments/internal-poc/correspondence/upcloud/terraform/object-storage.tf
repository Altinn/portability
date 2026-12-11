# Additive integration: does not modify any existing module addresses or flags.
variable "enable_object_storage" {
  type    = bool
  default = false
}

variable "object_storage_region" {
  type    = string
  default = "europe-1"
}

variable "object_storage_bucket_name" {
  type    = string
  default = "correspondence"
}

module "object_storage" {
  count       = var.enable_object_storage ? 1 : 0
  source      = "../../../../../cloud-providers/upcloud/terraform/modules/object-storage"
  name        = "${var.name_prefix}-storage"
  region      = var.object_storage_region
  network_id  = module.network.network_id
  bucket_name = var.object_storage_bucket_name
}

output "object_storage_id" {
  value = try(module.object_storage[0].service_id, null)
}

output "object_storage_endpoint" {
  value = try(module.object_storage[0].endpoint, null)
}

output "object_storage_bucket" {
  value = try(module.object_storage[0].bucket_name, null)
}

output "object_storage_region" {
  value = try(module.object_storage[0].region, null)
}

output "object_storage_runtime_credentials" {
  value     = try(module.object_storage[0].runtime_credentials, null)
  sensitive = true
}

output "object_storage_setup_credentials" {
  value     = try(module.object_storage[0].setup_credentials, null)
  sensitive = true
}
