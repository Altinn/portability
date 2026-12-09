variable "name" {
  type = string
}

variable "zone" {
  type = string
}

variable "network_id" {
  type = string
}

variable "network_cidr" {
  type = string
}

variable "compute" {
  type = string
}

variable "node_count" {
  type = number
}

variable "storage_gib" {
  type = number
}

variable "backups" {
  type = string
}

variable "postgresql_version" {
  type = string
}
