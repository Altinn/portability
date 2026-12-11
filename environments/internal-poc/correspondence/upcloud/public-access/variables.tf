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

variable "allow_all" {
  description = "Explicit opt-in to public IPv4 GET health access."
  type        = bool
  default     = false
}

variable "enable_api" {
  description = "Allow only the reviewed functional API routes and methods."
  type        = bool
  default     = false
}

variable "api_allow_all" {
  description = "Explicit opt-in to public IPv4 API access when enable_api and allow_all are true. Application authentication and authorization remain mandatory."
  type        = bool
  default     = false
}
