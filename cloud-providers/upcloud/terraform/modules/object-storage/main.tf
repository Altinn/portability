resource "upcloud_managed_object_storage" "poc" {
  name              = var.name
  region            = var.region
  configured_status = "started"

  # The management API is public; the S3 data plane is private only.
  network {
    name   = "private-access"
    type   = "private"
    family = "IPv4"
    uuid   = var.network_id
  }
}

resource "upcloud_managed_object_storage_bucket" "correspondence" {
  service_uuid = upcloud_managed_object_storage.poc.id
  name         = var.bucket_name
}

locals {
  bucket_arn = "arn:aws:s3:::${upcloud_managed_object_storage_bucket.correspondence.name}"
  identities = {
    runtime = {
      username = "correspondence-app"
      policy = {
        Version = "2012-10-17"
        Statement = [
          {
            Effect   = "Allow"
            Action   = ["s3:ListBucket", "s3:GetBucketLocation", "s3:ListBucketMultipartUploads"]
            Resource = [local.bucket_arn]
          },
          {
            Effect = "Allow"
            Action = [
              "s3:GetObject", "s3:PutObject", "s3:DeleteObject",
              "s3:AbortMultipartUpload", "s3:ListMultipartUploadParts"
            ]
            Resource = ["${local.bucket_arn}/*"]
          }
        ]
      }
    }
    setup = {
      username = "correspondence-storage-setup"
      policy = {
        Version = "2012-10-17"
        Statement = [
          {
            Effect   = "Allow"
            Action   = ["s3:GetBucketLocation", "s3:GetBucketVersioning", "s3:PutBucketVersioning", "s3:ListBucketVersions"]
            Resource = [local.bucket_arn]
          },
          {
            Effect   = "Allow"
            Action   = ["s3:DeleteObjectVersion"]
            Resource = ["${local.bucket_arn}/_connectivity/*"]
          }
        ]
      }
    }
  }
}

resource "upcloud_managed_object_storage_user" "identity" {
  for_each     = local.identities
  service_uuid = upcloud_managed_object_storage.poc.id
  username     = each.value.username
}

resource "upcloud_managed_object_storage_policy" "identity" {
  for_each     = local.identities
  service_uuid = upcloud_managed_object_storage.poc.id
  name         = each.value.username
  description  = "Correspondence PoC ${each.key} permissions"
  document     = urlencode(jsonencode(each.value.policy))
}

resource "upcloud_managed_object_storage_user_policy" "identity" {
  for_each     = local.identities
  service_uuid = upcloud_managed_object_storage.poc.id
  username     = upcloud_managed_object_storage_user.identity[each.key].username
  name         = upcloud_managed_object_storage_policy.identity[each.key].name
}

resource "upcloud_managed_object_storage_user_access_key" "identity" {
  for_each     = local.identities
  service_uuid = upcloud_managed_object_storage.poc.id
  username     = upcloud_managed_object_storage_user.identity[each.key].username
  status       = "Active"
  depends_on   = [upcloud_managed_object_storage_user_policy.identity]
}
