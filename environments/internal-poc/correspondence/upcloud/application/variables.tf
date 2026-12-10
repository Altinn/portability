variable "kubeconfig_path" {
  type = string
}
variable "cluster_id" {
  type = string
}
variable "application_mode" {
  type = string
  validation {
    condition     = contains(["smoke", "correspondence"], var.application_mode)
    error_message = "Use smoke or correspondence."
  }
}
variable "image" {
  type = string
}
variable "environment_variables" {
  type    = map(string)
  default = {}
}
variable "secret_environment_variables" {
  type      = map(string)
  default   = {}
  sensitive = true
}
variable "create_registry_pull_secret" {
  type    = bool
  default = false
}
variable "registry_server" {
  type    = string
  default = ""
}
variable "registry_username" {
  type    = string
  default = ""
}
variable "registry_password" {
  type      = string
  default   = ""
  sensitive = true
}
