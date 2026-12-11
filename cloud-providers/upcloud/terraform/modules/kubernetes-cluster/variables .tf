variable "name" {
  type = string
}

variable "zone" {
  type = string
}

variable "network_id" {
  type = string
}

variable "cluster_plan" {
  type = string
}

variable "node_plan" {
  type = string
}

variable "node_count" {
  type = number
}

variable "control_plane_cidrs" {
  type = set(string)
}

variable "kubernetes_version" {
  type    = string
  default = null
}
