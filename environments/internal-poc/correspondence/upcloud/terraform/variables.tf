variable "name_prefix" {
  type    = string
  default = "altinn-corr-internal-poc"
}

variable "zone" {
  type    = string
  default = "fi-hel1"
}

variable "network_cidr" {
  type    = string
  default = "10.20.0.0/24"
}

variable "enable_postgresql" {
  type    = bool
  default = false
}

variable "enable_kubernetes" {
  type    = bool
  default = false
}

variable "enable_valkey" {
  type    = bool
  default = false
}

variable "postgresql_compute" {
  type    = string
  default = "rdb.standard.2CPU-8GB"
}

variable "postgresql_node_count" {
  type    = number
  default = 1
}

variable "postgresql_storage_gib" {
  type    = number
  default = 20
}

variable "postgresql_backups" {
  type    = string
  default = "regular"
}

variable "postgresql_version" {
  type    = string
  default = "17"
}

variable "kubernetes_cluster_plan" {
  type    = string
  default = "dev-md"
}

variable "kubernetes_node_plan" {
  type    = string
  default = "PREMIUM-2xCPU-4GB"
}

variable "kubernetes_node_count" {
  type    = number
  default = 2
}

variable "kubernetes_version" {
  type    = string
  default = null
}

variable "kubernetes_control_plane_cidrs" {
  type    = set(string)
  default = []
}

variable "valkey_plan" {
  type    = string
  default = "1x1xCPU-2GB"
}
