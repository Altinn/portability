output "service_id" {
  value = upcloud_managed_object_storage.poc.id
}

output "endpoint" {
  value = "https://${one([for e in upcloud_managed_object_storage.poc.endpoint : e.domain_name if e.type == "private"])}"
}

output "bucket_name" {
  value = upcloud_managed_object_storage_bucket.correspondence.name
}

output "region" {
  value = var.region
}

output "runtime_credentials" {
  sensitive = true
  value = {
    access_key_id     = upcloud_managed_object_storage_user_access_key.identity["runtime"].access_key_id
    secret_access_key = upcloud_managed_object_storage_user_access_key.identity["runtime"].secret_access_key
  }
}

output "setup_credentials" {
  sensitive = true
  value = {
    access_key_id     = upcloud_managed_object_storage_user_access_key.identity["setup"].access_key_id
    secret_access_key = upcloud_managed_object_storage_user_access_key.identity["setup"].secret_access_key
  }
}
