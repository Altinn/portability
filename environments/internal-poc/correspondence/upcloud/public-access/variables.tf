variable "kubeconfig_path" {
  type = string
}
variable "cluster_id" {
  type = string
}
variable "enable_public_access" {
  type    = bool
  default = false
}
variable "allowed_cidrs" {
  type    = list(string)
  default = []
  validation {
    condition = length(var.allowed_cidrs) <= 10 && alltrue([
      for cidr in var.allowed_cidrs : can(cidrnetmask(cidr)) && endswith(cidr, "/32")
    ])
    error_message = "Use at most ten explicitly approved public IPv4 /32 addresses."
  }
}
