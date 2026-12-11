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
  health_paths = ["/healthz", "/health"]
  api_paths = {
    GET = [
      "^/correspondence/api/v1/correspondence$",
      "^/correspondence/api/v1/correspondence/[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}(/(details|content))?$",
      "^/correspondence/api/v1/correspondence/[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}/attachment/[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}/download$",
      "^/correspondence/api/v1/attachment/[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}(/(details|download))?$",
    ]
    POST = [
      "^/correspondence/api/v1/correspondence(/upload)?$",
      "^/correspondence/api/v1/correspondence/[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}/(markasread|confirm)$",
      "^/correspondence/api/v1/attachment$",
      "^/correspondence/api/v1/attachment/[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}/upload$",
    ]
    DELETE = [
      "^/correspondence/api/v1/correspondence/[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}/purge$",
    ]
  }
  api_public = var.enable_api && var.api_allow_all
  restrict_source = !var.allow_all || (var.enable_api && !local.api_public)
  rules = concat([
    for restricted in [true] : {
      name               = "deny-unapproved-source"
      priority           = 100
      matching_condition = "and"
      matchers = concat([for cidr in var.allowed_cidrs : {
        type         = "src_ip"
        inverse      = true
        match_src_ip = { value = cidr }
      }], [for path in local.health_paths : {
        type       = "path"
        inverse    = true
        match_path = { method = "exact", value = path, ignore_case = false }
      } if var.allow_all])
      actions = local.deny_action
    } if local.restrict_source
  ], [
    for health_only in [true] : {
      name               = "deny-non-health-path"
      priority           = 90
      matching_condition = "and"
      matchers = [for path in local.health_paths : {
        type       = "path"
        inverse    = true
        match_path = { method = "exact", value = path, ignore_case = false }
      }]
      actions = local.deny_action
    } if !var.enable_api
  ], [
    for health_only in [true] : {
      name               = "deny-non-get"
      priority           = 80
      matching_condition = "and"
      matchers = [{
        type              = "http_method"
        inverse           = true
        match_http_method = { value = "GET" }
      }]
      actions = local.deny_action
    } if !var.enable_api
  ], [
    for api in [true] : {
      name               = "deny-unlisted-method"
      priority           = 90
      matching_condition = "and"
      matchers = [for method in sort(keys(local.api_paths)) : {
        type              = "http_method"
        inverse           = true
        match_http_method = { value = method }
      }]
      actions = local.deny_action
    } if var.enable_api
  ], [
    for method, paths in local.api_paths : {
      name               = "deny-${lower(method)}-path"
      priority           = 80
      matching_condition = "and"
      matchers = concat([{
        type              = "http_method"
        inverse           = false
        match_http_method = { value = method }
      }], [for pattern in paths : {
        type       = "path"
        inverse    = true
        match_path = { method = "regexp", value = pattern, ignore_case = false }
      }], [for path in local.health_paths : {
        type       = "path"
        inverse    = true
        match_path = { method = "exact", value = path, ignore_case = false }
      } if method == "GET"])
      actions = local.deny_action
    } if var.enable_api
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
      condition     = local.restrict_source ? length(var.allowed_cidrs) > 0 : length(var.allowed_cidrs) == 0
      error_message = "IP-restricted mode requires approved IPv4 /32 addresses; fully public mode requires an empty effective allowlist."
    }
    precondition {
      condition     = !local.api_public || var.allow_all
      error_message = "Public API mode requires public health mode (allow_all=true)."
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

output "allow_all" {
  value = var.allow_all
}
output "api_enabled" {
  value = var.enable_api
}

output "api_allow_all" {
  value = local.api_public
}
