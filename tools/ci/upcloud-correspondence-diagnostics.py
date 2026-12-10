"""Read-only diagnostics: raw logs and API payloads are never emitted or persisted."""
import json
import re
import subprocess
import sys

NS = "correspondence"
CONTAINER = "correspondence"
SELECTOR = "app.kubernetes.io/name=correspondence,app.kubernetes.io/managed-by=terraform"
REASONS = set("Running Waiting Terminated Completed Error OOMKilled ContainerCannotRun StartError CrashLoopBackOff ImagePullBackOff ErrImagePull CreateContainerConfigError CreateContainerError ContainerCreating PodInitializing Unknown Pending Succeeded Failed Evicted DeadlineExceeded Unhealthy Killing BackOff FailedScheduling FailedMount FailedAttachVolume Failed FailedCreate Pulled Pulling Created Started SuccessfulCreate SuccessfulDelete FailedKillPod SandboxChanged FailedCreatePodSandBox ProgressDeadlineExceeded ReplicaFailure MinimumReplicasUnavailable MinimumReplicasAvailable NewReplicaSetAvailable ReplicaSetUpdated ScalingReplicaSet".split())
# Fixed labels only; no captured log text, exception messages, key names, or endpoints.
RULES = {
    "POSTGRES_EXCEPTION": r"\bNpgsql(?:\.PostgresException|\.NpgsqlException)|\bPostgresException\b",
    "POSTGRES_MIGRATION": r"Microsoft\.EntityFrameworkCore\.Migrations|\bMigrator\.Migrate\b|Applying migration|Migration failed",
    "POSTGRES_PERMISSION_DENIED": r"permission denied for (?:schema|table|database|sequence|relation|function)|must be owner of|must be superuser",
    "POSTGRES_AUTHENTICATION": r"password authentication failed|no pg_hba\.conf entry",
    "POSTGRES_EXTENSION": r"extension .{0,120}(?:is not available|does not exist|must be installed)|could not open extension control file",
    "REDIS_CONNECTION_EXCEPTION": r"RedisConnectionException|RedisTimeoutException|RedisServerException|StackExchange\.Redis.*(?:Exception|UnableToConnect)|It was not possible to connect to the redis server",
    "REDIS_AUTHENTICATION": r"\bWRONGPASS\b|\bNOAUTH\b|AUTH failed|AuthenticationFailure|invalid username-password pair",
    "REDIS_ACL": r"\bNOPERM\b|no permissions to run the|no permissions to access",
    "TLS_CERTIFICATE": r"RemoteCertificate(?:NameMismatch|ChainErrors|NotAvailable)|certificate (?:verify failed|validation failed|chain|is invalid)|UntrustedRoot|PartialChain|AuthenticationException|SSL connection could not be established",
    "CERTIFICATE_FILE": r"(?:FileNotFoundException|DirectoryNotFoundException|UnauthorizedAccessException).{0,200}(?:cert|\.pem)|(?:certs/|\.pem).{0,160}(?:permission denied|read-only file system)",
    "POSTGRESQL_CA_PATH_REFERENCED": r"/app/certs/postgresql-ca\.pem",
    "CERTIFICATE_FILE_NOT_FOUND": r"(?:FileNotFoundException|DirectoryNotFoundException).{0,250}(?:cert|\.pem)",
    "CERTIFICATE_FILE_ACCESS_DENIED": r"(?:UnauthorizedAccessException|IOException).{0,250}(?:cert|\.pem)|(?:certs/|\.pem).{0,160}(?:permission denied|read-only file system|access.{0,30}denied)",
    "DOTNET_CONFIG_VALIDATION": r"OptionsValidationException|ConfigurationErrorsException|Value cannot be null|Missing required configuration|configuration (?:is missing|not found)|ArgumentNullException",
    "AZURE_IDENTITY_OR_KEYVAULT": r"DefaultAzureCredential|CredentialUnavailableException|AuthenticationFailedException|Azure\.Security\.KeyVault|ManagedIdentityCredential",
    "MASKINPORTEN_OR_TOKEN": r"Maskinporten.*(?:Exception|failed|error)|invalid_client|invalid_grant|invalid_scope|SecurityTokenException",
    "S3_ERROR": r"AmazonS3Exception|Amazon\.S3.*Exception|SignatureDoesNotMatch|InvalidAccessKeyId|NoSuchBucket",
    "HANGFIRE_ERROR": r"Hangfire.*Exception|Hangfire.*(?:failed|error)",
    "DNS_OR_NETWORK": r"Name or service not known|No such host is known|Temporary failure in name resolution|Connection refused|Connection timed out|Network is unreachable|SocketException",
    "MEMORY_ERROR": r"OutOfMemoryException|out of memory|OOMKilled",
    "HTTP_BIND_ERROR": r"Failed to bind to address|Address already in use|AddressInUseException|Unable to bind",
    "UNHANDLED_EXCEPTION": r"Unhandled exception|Fatal error|Application startup exception|Hosting failed to start",
    "HTTP_HOST_STARTED": r"Now listening on:|Application started\. Press Ctrl\+C",
}
SQLSTATES = {"42501":"insufficient_privilege", "28P01":"invalid_password", "28000":"invalid_authorization", "3D000":"invalid_catalog", "3F000":"invalid_schema", "42P01":"undefined_table", "42704":"undefined_object", "42883":"undefined_function", "0A000":"feature_not_supported", "55000":"object_not_in_prerequisite_state", "58P01":"undefined_file", "08001":"unable_to_connect", "08006":"connection_failure", "53300":"too_many_connections", "57014":"query_canceled", "23505":"unique_violation", "42P07":"duplicate_table", "42710":"duplicate_object", "25P02":"failed_transaction", "25006":"read_only_transaction"}


def safe_reason(value):
    return value if isinstance(value, str) and value in REASONS else "Other/unknown"


def num(value):
    return str(value) if type(value) is int else "unknown"


def kubectl(*args):
    return subprocess.run(["kubectl", "--request-timeout=20s", "-n", NS, *args], capture_output=True, text=True, errors="replace", timeout=35, check=False)


def get_json(*args):
    r = kubectl(*args)
    if r.returncode:
        raise RuntimeError("Kubernetes metadata query failed (details suppressed).")
    return json.loads(r.stdout)


def classify(text):
    found = [name for name, pattern in RULES.items() if re.search(pattern, text, re.I)]
    # Match known codes in typical Npgsql error headers or explicit SQLSTATE fields.
    for state, meaning in SQLSTATES.items():
        pattern = rf"(?im)(?:\bSqlState\s*[:=]\s*|\bSQLSTATE\s*[:=]?\s*|\bPostgresException\s*(?:\([^)]*\))?\s*:\s*){state}\b|^\s*{state}\s*:"
        if re.search(pattern, text):
            found.append(f"SQLSTATE {state} ({meaning})")
    return found


def report_text(label, text):
    findings = classify(text)
    print(f"  {label}: " + (", ".join(findings) if findings else "no known signature"))


def main():
    dep = get_json("get", "deployment", CONTAINER, "-o", "json")
    status = dep.get("status", {})
    print("Deployment: desired=" + num(dep.get("spec", {}).get("replicas")) + " updated=" + num(status.get("updatedReplicas", 0)) + " ready=" + num(status.get("readyReplicas", 0)) + " available=" + num(status.get("availableReplicas", 0)))
    for condition in status.get("conditions", []):
        kind = condition.get("type")
        if kind in ("Available", "Progressing", "ReplicaFailure"):
            print(f"  {kind}: {condition.get('status') == 'True'}; reason={safe_reason(condition.get('reason'))}")
    pods = get_json("get", "pods", "-l", SELECTOR, "-o", "json").get("items", [])
    print("Matching pods: " + num(len(pods)))
    if not pods:
        print("No matching pod found; review Deployment and ReplicaSet events securely.")
        return 1
    # Bound diagnostic scope; newest pods first. No raw pod spec/env or event messages emitted.
    pods.sort(key=lambda p: p.get("metadata", {}).get("creationTimestamp", ""), reverse=True)
    for i, pod in enumerate(pods[:5], 1):
        meta, ps = pod.get("metadata", {}), pod.get("status", {})
        name, uid = meta.get("name", ""), meta.get("uid", "")
        if not re.fullmatch(r"correspondence-[a-z0-9-]+", name) or not re.fullmatch(r"[0-9a-fA-F-]{36}", uid):
            print("Unexpected pod identity; skipped.")
            continue
        print(f"Pod {i}: phase={safe_reason(ps.get('phase'))}")
        for cs in ps.get("containerStatuses", []):
            if cs.get("name") != CONTAINER:
                continue
            print(f"  Ready={cs.get('ready') is True}; started={cs.get('started') is True}; restarts={num(cs.get('restartCount'))}")
            for label, state in (("Current", cs.get("state", {})), ("Previous", cs.get("lastState", {}))):
                for key in ("running", "waiting", "terminated"):
                    if key not in state:
                        continue
                    info = state[key]
                    print(f"  {label}: {key}; reason={safe_reason(info.get('reason'))}; exitCode={num(info.get('exitCode'))}; signal={num(info.get('signal'))}")
        for cs in ps.get("initContainerStatuses", []):
            if cs.get("name") != "prepare-postgresql-ca":
                continue
            for key in ("running", "waiting", "terminated"):
                if key in cs.get("state", {}):
                    info = cs["state"][key]
                    print(f"  CA init: {key}; reason={safe_reason(info.get('reason'))}; exitCode={num(info.get('exitCode'))}")
            init_log = kubectl("logs", name, "-c", "prepare-postgresql-ca", "--tail=30", "--limit-bytes=8192")
            if init_log.returncode == 0:
                print("  CA init marker: " + ("POSTGRESQL_CA_FILE_PREPARED" if "POSTGRESQL_CA_FILE_PREPARED" in init_log.stdout.splitlines() else "not found"))
        events = kubectl("get", "events", "--field-selector", "involvedObject.uid="+uid, "-o", "json")
        if events.returncode == 0:
            for event in json.loads(events.stdout).get("items", [])[:40]:
                reason = safe_reason(event.get("reason"))
                msg = event.get("message", "")
                markers = []
                for label, pattern in (("startup-probe", r"startup probe"), ("readiness-probe", r"readiness probe"), ("liveness-probe", r"liveness probe"), ("connection-refused", r"connection refused"), ("timeout", r"timed out|deadline exceeded"), ("HTTP-404", r"statuscode: 404|status code: 404"), ("HTTP-500", r"statuscode: 500|status code: 500"), ("HTTP-503", r"statuscode: 503|status code: 503"), ("OOM", r"OOMKilled|out of memory")):
                    if re.search(pattern, msg, re.I): markers.append(label)
                print(f"  Event: {reason}; count={num(event.get('count', 1))}" + ("; " + ", ".join(markers) if markers else ""))
        else:
            print("  Pod events unavailable.")
        for label, previous in (("Current logs", False), ("Previous logs", True)):
            args = ["logs", name, "-c", CONTAINER, "--tail=1000", "--limit-bytes=524288"]
            if previous: args.append("--previous")
            log = kubectl(*args)
            if log.returncode:
                print(f"  {label}: unavailable (no raw error emitted)")
            else:
                report_text(label, log.stdout)
    print("DIAGNOSTICS_COMPLETE (classification only; no raw logs or secrets emitted)")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        print("Diagnostics failed (raw exception suppressed to protect credentials).", file=sys.stderr)
        sys.exit(1)
