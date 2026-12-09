terraform {
  required_version = ">= 1.10.0"

  required_providers {
    upcloud = {
      source  = "UpCloudLtd/upcloud"
      version = "~> 5.49.0"
    }
  }
}

provider "upcloud" {}