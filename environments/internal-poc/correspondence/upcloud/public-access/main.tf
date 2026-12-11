# Separate state: never changes the private Correspondence Service or Deployment.
locals {
  deny_action = [{
    type = "http_return"
    action_http_return = {
      status       = 403
      content_type = "text/plain"
      payload      = base64encode("CORRESPONDENCE_POC_ACCESS_DENIED")
    }
  }]
  rules = concat([
    for allow_all in [var.allow_all] : {
      name               = "deny-unapproved-source"
      priority           = 100
      matching_condition = "and"
      matchers = [for cidr in var.allowed_cidrs : {
        type         = "src_ip"
        inverse      = true
        match_src_ip = { value = cidr }
      }]
      actions = local.deny_action
    } if !allow_all
  ], [
    {
      name               = "deny-non-health-path"
      priority           = 90
      matching_condition = "and"
      matchers = [for path in ["/healthz", "/health"] : {
        type       = "path"
        inverse    = true
        match_path = { method = "exact", value = path, ignore_case = false }
      }]
      actions = local.deny_action
    },
    {
      name               = "deny-non-get"
      priority           = 80
      matching_condition = "and"
      matchers = [{
        type              = "http_method"
        inverse           = true
        match_http_method = { value = "GET" }
      }]
      actions = local.deny_action
    }
  ])
  lb_config = {
    name = "altinn-corr-poc-public"
    plan = "development"
    frontends = [{
      name     = "https"
      mode     = "http"
      port     = 443
      networks = [{ name = "public-IPv4" }]
      # Port 443 in HTTP mode triggers UpCloud automatic TLS provisioning.
      rules = local.rules
    }]
    backends = [{
      name = "https"
      properties = {
        health_check_type            = "http"
        health_check_url             = "/healthz"
        health_check_expected_status = 200
        health_check_interval        = 10
      }
    }]
  }
}
resource "kubernetes_service_v1" "public" {
  count = var.enable_public_access ? 1 : 0
  metadata {
    name      = "correspondence-public"
    namespace = "correspondence"
    annotations = {
      "service.beta.kubernetes.io/upcloud-load-balancer-config" = jsonencode(local.lb_config)
    }
  }
  spec {
    type = "LoadBalancer"
    selector = {
      "app.kubernetes.io/managed-by" = "terraform"
      "app.kubernetes.io/name"       = "correspondence"
    }
    external_traffic_policy = "Cluster"
    port {
      name        = "https"
      protocol    = "TCP"
      port        = 443
      target_port = "2525"
    }
  }
  wait_for_load_balancer = true
  timeouts {
    create = "20m"
  }
  lifecycle {
    precondition {
      condition     = var.allow_all ? length(var.allowed_cidrs) == 0 : length(var.allowed_cidrs) > 0
      error_message = "Public mode requires an empty allowlist; restricted mode requires at least one approved IPv4 /32."
    }
    ignore_changes = [metadata[0].annotations["service.beta.kubernetes.io/upcloud-load-balancer-id"]]
  }
}
output "cluster_id" {
  value = var.cluster_id
}
output "public_hostname" {
  value = try(kubernetes_service_v1.public[0].status[0].load_balancer[0].ingress[0].hostname, null)
}
output "public_https_url" {
  value = try("https://${kubernetes_service_v1.public[0].status[0].load_balancer[0].ingress[0].hostname}", null)
}
output "expected_rules" {
  value = var.enable_public_access ? local.rules : null
}
output "allowed_cidrs" {
  value = var.allowed_cidrs
}
