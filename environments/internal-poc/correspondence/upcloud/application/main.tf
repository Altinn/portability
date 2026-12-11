# Separate root: infrastructure plan does not require Kubernetes API access.
module "application" {
  source                       = "../../../../../cloud-providers/upcloud/terraform/modules/application"
  name                         = "correspondence"
  namespace                    = "correspondence"
  replicas                     = 1
  image                        = var.image
  container_port               = var.application_mode == "correspondence" ? 2525 : 8080
  health_path                  = var.application_mode == "correspondence" ? "/healthz" : "/"
  environment_variables        = var.environment_variables
  secret_environment_variables = var.secret_environment_variables
  create_registry_pull_secret  = var.create_registry_pull_secret
  registry_server               = var.registry_server
  registry_username             = var.registry_username
  registry_password             = var.registry_password
  cpu_request                   = var.application_mode == "correspondence" ? "500m" : "100m"
  cpu_limit                     = var.application_mode == "correspondence" ? "1100m" : "500m"
  memory_request                = var.application_mode == "correspondence" ? "1Gi" : "128Mi"
  memory_limit                  = var.application_mode == "correspondence" ? "2Gi" : "512Mi"
}
