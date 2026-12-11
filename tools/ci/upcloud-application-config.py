"""Generate private Terraform input files for the UpCloud Correspondence app."""
import json
import os
import pathlib
import re
import sys
from urllib.parse import urlparse

REQUIRED = {
    "MaskinportenSettings__ClientId", "MaskinportenSettings__EncodedJwk",
    "AltinnOptions__PlatformSubscriptionKey", "AltinnOptions__AccessManagementSubscriptionKey",
    "AltinnIdProviderSettings__ClientId", "AltinnIdProviderSettings__ClientSecret",
    "GeneralSettings__CorrespondenceBaseUrl",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def generate(env, work):
    mode = "smoke" if env["TF_ACTION"] == "destroy" else env["APP_MODE"]
    require(mode in ("smoke", "correspondence"), "Invalid application mode")
    cluster = (work / "cluster-id").read_text().strip()
    result = {
        "kubeconfig_path": env["KUBECONFIG"], "cluster_id": cluster,
        "application_mode": mode, "image": "docker.io/nginxinc/nginx-unprivileged:1.28-alpine",
        "environment_variables": {}, "secret_environment_variables": {},
    }
    if mode == "smoke":
        return result
    require(env.get("TEST_CONFIG_CONFIRMED") == "true", "Confirm that image and integration credentials are approved for test/TT02 only")
    image = env.get("APP_IMAGE", "").strip()
    require(re.fullmatch(r"[a-zA-Z0-9.-]+(?::[0-9]+)?/[a-zA-Z0-9._/-]+@sha256:[0-9a-f]{64}", image), "Set UPCLOUD_CORRESPONDENCE_IMAGE to an approved, digest-pinned image")
    password = env.get("APP_PASSWORD", "")
    require(re.fullmatch(r"[0-9a-fA-F]{64}", password), "Missing or invalid UPCLOUD_CORRESPONDENCE_DB_PASSWORD")
    redis = (work / "redis-connection").read_text().strip()
    redis_ca = env.get("REDIS_CA", "")
    require(redis and re.search(r"(?:^|,)ssl=true(?:,|$)", redis, re.I), "The feat/scaleway image requires a private Redis/Valkey TLS connection. Deploy and verify managed Valkey first")
    require("-----BEGIN CERTIFICATE-----" in redis_ca, "Supply UPCLOUD_CORRESPONDENCE_REDIS_CA_PEM for the known ported image")
    try:
        extra = json.loads(env.get("APP_SECRETS", ""))
    except (ValueError, TypeError):
        raise ValueError("UPCLOUD_CORRESPONDENCE_APPLICATION_SECRETS_JSON must be a JSON object") from None
    require(isinstance(extra, dict) and all(isinstance(k,str) and isinstance(v,str) and v.strip() for k,v in extra.items()), "Application secrets must be nonempty strings")
    require(REQUIRED <= extra.keys(), "Missing required TT02 configuration: " + ", ".join(sorted(REQUIRED - extra.keys())))
    require(all(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", k) for k in extra), "Invalid application secret environment variable name")
    protected = ("ASPNETCORE_", "DatabaseOptions__", "AttachmentStorageOptions__", "MaskinportenJwkRotationSettings__", "GeneralSettings__Redis")
    require(not any(k.startswith(protected) for k in extra), "Extra configuration must not override generated infrastructure or rotation settings")
    # Only reviewed keys from the original PoC; StatisticsApiKey is optional.
    require(set(extra) <= REQUIRED | {"StatisticsApiKey"}, "Unreviewed application setting in JSON; extend allowlist after reviewing source")
    url = urlparse(extra["GeneralSettings__CorrespondenceBaseUrl"])
    require(url.scheme == "https" and url.hostname and not url.username and not url.password, "Configure an approved future HTTPS PoC base URL")
    def read(name):
        return (work / name).read_text().strip()
    host, port = read("PGHOST"), read("PGPORT")
    require(re.fullmatch(r"[a-z0-9.-]+\.db\.upclouddatabases\.com", host) and port.isdigit(), "Unexpected PostgreSQL endpoint")
    s3_endpoint = read("app-endpoint")
    require(re.fullmatch(r"https://[a-z0-9-]+-private\.upcloudobjects\.com", s3_endpoint), "Unexpected private S3 endpoint")
    require(read("app-bucket") == "correspondence", "Unexpected application bucket")
    result["image"] = image
    result["environment_variables"] = {
        "ASPNETCORE_URLS": "http://+:2525",
        "ASPNETCORE_ENVIRONMENT": "ScalewayPoc",
        "MaskinportenJwkRotationSettings__Enabled": "false",
        "AttachmentStorageOptions__S3Endpoint": s3_endpoint,
        "AttachmentStorageOptions__S3Bucket": read("app-bucket"),
        "AttachmentStorageOptions__S3Region": read("app-region"),
    }
    result["secret_environment_variables"] = {
        **extra,
        "DatabaseOptions__ConnectionString": f"Host={host};Port={port};Database=correspondence;Username=correspondence_app;Password={password};SSL Mode=VerifyFull;Root Certificate=/app/certs/postgresql-ca.pem",
        "DatabaseOptions__SslRootCertificatePem": read("ca.crt"),
        "GeneralSettings__RedisConnectionString": redis,
        "GeneralSettings__RedisCaPem": redis_ca,
        "AttachmentStorageOptions__S3AccessKey": read("runtime-access_key_id"),
        "AttachmentStorageOptions__S3SecretKey": read("runtime-secret_access_key"),
    }
    username, token = env.get("REGISTRY_USERNAME", ""), env.get("REGISTRY_PASSWORD", "")
    require(bool(username) == bool(token), "Provide both registry username and read-only token, or neither for a public image")
    if token:
        result.update(create_registry_pull_secret=True, registry_server=image.split("/",1)[0], registry_username=username, registry_password=token)
    return result


def main():
    try:
        work = pathlib.Path(os.environ["WORK"])
        result = generate(os.environ, work)
        target = work / "app.tfvars.json"
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(result, f)
        print("Application configuration prepared (values not logged).")
    except (ValueError, KeyError, OSError) as exc:
        # Only controlled ValueError messages are emitted; never dump user JSON or env.
        print(str(exc) if isinstance(exc, ValueError) else "Required configuration file or input is missing", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
