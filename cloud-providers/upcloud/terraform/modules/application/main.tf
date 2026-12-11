locals {
  # The ported app writes its PostgreSQL CA to /app/certs at startup.
  # Only enable this volume for real application configuration, not smoke.
  prepare_postgresql_ca = contains(nonsensitive(keys(var.secret_environment_variables)), "DatabaseOptions__SslRootCertificatePem")

  labels = {
    "app.kubernetes.io/name"       = var.name
    "app.kubernetes.io/managed-by" = "terraform"
  }
}

resource "kubernetes_namespace_v1" "this" {
  metadata {
    name = var.namespace
  }
}

resource "kubernetes_secret_v1" "application" {
  metadata {
    name      = "${var.name}-environment"
    namespace = kubernetes_namespace_v1.this.metadata[0].name
  }

  data = var.secret_environment_variables
  type = "Opaque"
}

resource "kubernetes_secret_v1" "registry" {
  count = var.create_registry_pull_secret ? 1 : 0

  metadata {
    name      = "${var.name}-registry"
    namespace = kubernetes_namespace_v1.this.metadata[0].name
  }

  type = "kubernetes.io/dockerconfigjson"

  data = {
    ".dockerconfigjson" = jsonencode({
      auths = {
        (var.registry_server) = {
          username = var.registry_username
          password = var.registry_password
          auth     = base64encode("${var.registry_username}:${var.registry_password}")
        }
      }
    })
  }
}

resource "kubernetes_deployment_v1" "this" {
  # During the PoC we do not want Terraform apply to block for several
  # minutes if the application does not immediately become Ready.
  # Kubernetes probes still control pod health.
  wait_for_rollout = false

  metadata {
    name      = var.name
    namespace = kubernetes_namespace_v1.this.metadata[0].name
    labels    = local.labels
  }

  spec {
    replicas = var.replicas

    strategy {
      type = "Recreate"
    }

    selector {
      match_labels = local.labels
    }

    template {
      metadata {
        labels = local.labels
        annotations = {
          "portability.altinn.no/config-revision" = nonsensitive(sha256(jsonencode(var.secret_environment_variables)))
        }
      }

      spec {
        automount_service_account_token = false

        dynamic "security_context" {
          for_each = local.prepare_postgresql_ca ? [1] : []
          content {
            # Shared supplementary group; do not change the application UID.
            fs_group = "1654"
          }
        }

        dynamic "volume" {
          for_each = local.prepare_postgresql_ca ? [1] : []
          content {
            name = "postgresql-ca"
            empty_dir {}
          }
        }

        dynamic "init_container" {
          for_each = local.prepare_postgresql_ca ? [1] : []
          content {
            name              = "prepare-postgresql-ca"
            # Reuse the image already verified by the smoke deployment.
            image             = "docker.io/nginxinc/nginx-unprivileged:1.28-alpine"
            image_pull_policy = "IfNotPresent"
            command           = ["/bin/sh", "-ec"]
            args = [<<-SCRIPT
              umask 002
              if ! printf '%s\n' "$POSTGRESQL_CA_PEM" | grep -q '^-----BEGIN CERTIFICATE-----'; then
                echo 'PostgreSQL CA PEM missing or malformed' >&2
                exit 1
              fi
              printf '%s\n' "$POSTGRESQL_CA_PEM" > /app/certs/postgresql-ca.pem
              chmod 0664 /app/certs/postgresql-ca.pem
              test -s /app/certs/postgresql-ca.pem
              echo 'POSTGRESQL_CA_FILE_PREPARED'
            SCRIPT
            ]

            env {
              name = "POSTGRESQL_CA_PEM"
              value_from {
                secret_key_ref {
                  name = kubernetes_secret_v1.application.metadata[0].name
                  key  = "DatabaseOptions__SslRootCertificatePem"
                }
              }
            }

            volume_mount {
              name       = "postgresql-ca"
              mount_path = "/app/certs"
              read_only  = false
            }

            security_context {
              run_as_non_root            = true
              run_as_user                = "101"
              run_as_group               = "101"
              allow_privilege_escalation = false
              capabilities {
                drop = ["ALL"]
              }
            }

            resources {
              requests = { cpu = "10m", memory = "16Mi" }
              limits   = { cpu = "100m", memory = "64Mi" }
            }
          }
        }
        dynamic "image_pull_secrets" {
          for_each = var.create_registry_pull_secret ? [1] : []

          content {
            name = kubernetes_secret_v1.registry[0].metadata[0].name
          }
        }

        container {
          name              = var.name
          image             = var.image
          image_pull_policy = "IfNotPresent"

          dynamic "volume_mount" {
            for_each = local.prepare_postgresql_ca ? [1] : []
            content {
              name       = "postgresql-ca"
              mount_path = "/app/certs"
              read_only  = false
            }
          }

          port {
            name           = "http"
            container_port = var.container_port
          }

          dynamic "env" {
            for_each = var.environment_variables

            content {
              name  = env.key
              value = env.value
            }
          }

          dynamic "env" {
            for_each = nonsensitive(toset(keys(var.secret_environment_variables)))

            content {
              name = env.value

              value_from {
                secret_key_ref {
                  name = kubernetes_secret_v1.application.metadata[0].name
                  key  = env.value
                }
              }
            }
          }

          resources {
            requests = {
              cpu    = var.cpu_request
              memory = var.memory_request
            }

            limits = {
              cpu    = var.cpu_limit
              memory = var.memory_limit
            }
          }

          # Correspondence can take some time to initialize.
          # While startup_probe is failing, Kubernetes will not run
          # readiness/liveness checks against the container.
          startup_probe {
            http_get {
              path = var.health_path
              port = var.container_port
            }

            period_seconds    = 10
            timeout_seconds   = 5
            failure_threshold = 30
          }

          readiness_probe {
            http_get {
              path = var.health_path
              port = var.container_port
            }

            period_seconds    = 10
            timeout_seconds   = 5
            failure_threshold = 6
          }

          liveness_probe {
            http_get {
              path = var.health_path
              port = var.container_port
            }

            period_seconds    = 30
            timeout_seconds   = 5
            failure_threshold = 3
          }
        }
      }
    }
  }
}

resource "kubernetes_service_v1" "internal" {
  metadata {
    name      = var.name
    namespace = kubernetes_namespace_v1.this.metadata[0].name
  }

  spec {
    selector = local.labels
    type     = "ClusterIP"
    port {
      name        = "http"
      port        = 80
      target_port = tostring(var.container_port)
      protocol    = "TCP"
    }
  }
}
