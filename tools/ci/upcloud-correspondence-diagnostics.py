"""Read-only diagnostics: raw logs and API payloads are never emitted or persisted."""
import json
import http.client
import ipaddress
import socket
import time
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


# More specific fixed signatures for HTTP request pipeline failures.
RULES.update({
    "HTTP_REQUEST_PIPELINE_EXCEPTION": r"An unhandled exception has occurred while executing the request|An unhandled exception was thrown by the application|ExceptionHandlerMiddleware|DeveloperExceptionPageMiddleware",
    "INVALID_OPERATION_EXCEPTION": r"\bInvalidOperationException\b",
    "NULL_REFERENCE_EXCEPTION": r"\bNullReferenceException\b",
    "ARGUMENT_EXCEPTION": r"\bArgument(?:Null|OutOfRange)?Exception\b",
    "FORMAT_EXCEPTION": r"\b(?:FormatException|UriFormatException|JsonException)\b",
    "NOT_SUPPORTED_EXCEPTION": r"\bNotSupportedException\b",
    "HTTP_REQUEST_EXCEPTION": r"\bHttpRequestException\b",
    "TIMEOUT_EXCEPTION": r"\b(?:TimeoutException|TaskCanceledException)\b",
    "CRYPTOGRAPHIC_EXCEPTION": r"\bCryptographicException\b",
    "TYPE_LOAD_EXCEPTION": r"\b(?:TypeLoadException|FileLoadException|MissingMethodException)\b",
    "DEPENDENCY_INJECTION": r"Unable to resolve service for type|No service for type|Cannot resolve scoped service|Cannot consume scoped service|ServiceProviderEngineScope|ActivatorUtilities",
    "OPTIONS_VALIDATION": r"OptionsValidationException|OptionsFactory|OptionsMonitor|OptionsManager",
    "AUTHENTICATION_PIPELINE": r"AuthenticationMiddleware|AuthenticationHandler|JwtBearerHandler|No authenticationScheme was specified|No DefaultChallengeScheme|IdentityModel",
    "AUTHORIZATION_PIPELINE": r"AuthorizationMiddleware|AuthorizationPolicy|AuthorizationService",
    "CONTROLLER_ACTIVATION": r"ControllerFactoryProvider|ControllerActivator|ControllerActionInvoker|ControllerActionInvokerProvider",
    "HEALTH_CONTROLLER": r"\bHealthController\b",
    "HEALTH_CHECK_MIDDLEWARE": r"HealthCheckMiddleware|HealthCheckService|HealthCheckRegistration",
    "HTTP_ROUTING": r"EndpointRoutingMiddleware|EndpointMiddleware|AmbiguousMatchException|MatcherPolicy",
    "HTTP_HOST_FILTERING": r"HostFilteringMiddleware|Invalid Hostname|Host is not allowed",
    "HTTPS_REDIRECTION": r"HttpsRedirectionMiddleware|Failed to determine the https port",
    "MASKINPORTEN_COMPONENT": r"Maskinporten(?:Client|Service|Settings|TokenProvider)|Altinn\.ApiClients\.Maskinporten",
    "AZURE_BLOB_COMPONENT": r"Azure\.Storage\.Blobs|BlobServiceClient|BlobContainerClient",
    "S3_COMPONENT": r"Amazon\.S3|S3AttachmentStorage",
    "REDIS_COMPONENT": r"StackExchange\.Redis|RedisCache|RedisXmlRepository",
    "HANGFIRE_COMPONENT": r"Hangfire\.",
    "POSTGRES_COMPONENT": r"Npgsql\.|Microsoft\.EntityFrameworkCore",
    "HTTP_401_OR_403_DEPENDENCY": r"(?:status code|statuscode|response status code)[^\r\n]{0,30}\b(?:401|403)\b",
    "CONNECTION_STRING_FORMAT": r"Format of the initialization string|Keyword not supported|Invalid connection string|ConnectionString property has not been initialized",
    "MISSING_CONFIGURATION": r"(?:configuration|setting|option)[^\r\n]{0,100}(?:required|missing|not configured|must be provided)",
})



# Fixed known exception-message fragments: never emit the matched text, URLs,
# arbitrary option names, exception messages, or stack traces.
DETAIL_RULES = {
    "JWT_MISSING_AUTHORITY_OR_METADATA": r"(?:Authority or MetadataAddress|MetadataAddress or Authority).{0,100}(?:must be provided|must be set|is required)|(?:Provide|specify).{0,80}(?:Authority or MetadataAddress|MetadataAddress or Authority)",
    "JWT_HTTPS_METADATA_REQUIRED": r"(?:MetadataAddress or Authority|Authority or MetadataAddress).{0,100}(?:must use HTTPS|must be HTTPS)|RequireHttpsMetadata.{0,100}(?:HTTPS|development)",
    "JWT_MISSING_CONFIGURATION_MANAGER": r"(?:ConfigurationManager|configuration manager).{0,100}(?:must be provided|must be set|is required)",
    "JWT_METADATA_FETCH_FAILED": r"IDX20803|IDX20804|IDX20807|IDX20806|IDX20809",
    "AUTH_MISSING_DEFAULT_SCHEME": r"No authenticationScheme was specified|no DefaultChallengeScheme|no DefaultAuthenticateScheme",
    "AUTH_HANDLER_NOT_REGISTERED": r"No authentication handler is registered|No sign-in authentication handlers are registered",
    "AUTH_DUPLICATE_SCHEME": r"Scheme already exists",
    "OPTIONS_VALIDATION_EXCEPTION_TYPE": r"\bOptionsValidationException\b",
    "OPTIONS_REQUIRED_FIELD": r"DataAnnotation validation failed|The .{1,100} field is required|validation failed for .{1,100} with error",
    "DI_SERVICE_NOT_REGISTERED": r"Unable to resolve service for type|No service for type.{0,200}has been registered",
    "DI_SCOPED_FROM_ROOT": r"Cannot resolve scoped service|Cannot consume scoped service",
    "HANGFIRE_STORAGE_NOT_INITIALIZED": r"JobStorage\.Current property value has not been initialized|JobStorage instance has not been initialized|JobStorage has not been initialized",
    "HANGFIRE_SERVICES_NOT_REGISTERED": r"Hangfire service has not been added|(?:AddHangfire|AddHangfireServer).{0,100}(?:must be called|must be registered|call first)",
    "HANGFIRE_DASHBOARD_AUTH": r"Hangfire\.Dashboard\.[^\r\n]{0,180}(?:Authorization|Authentication|Middleware)",
    "HANGFIRE_POSTGRES_STORAGE": r"Hangfire\.PostgreSql\.|PostgreSqlStorageException",
    "JWT_POSTCONFIGURE_FRAME": r"JwtBearerPostConfigureOptions\.PostConfigure",
    "AUTH_OPTIONS_FACTORY_FRAME": r"OptionsFactory`1\.Create|OptionsFactory.*\.Create",
    "AUTH_JWT_HANDLER_FRAME": r"JwtBearerHandler|JwtBearerOptions",
    "AUTH_ALTINN_HANDLER_FRAME": r"Altinn\.[\w.]{0,180}(?:AuthenticationHandler|AuthenticationOptions)",
    "MASKINPORTEN_OPTIONS_FRAME": r"Maskinporten(?:Settings|Options|ClientOptions|ClientConfiguration)",
    "ALTINN_ID_PROVIDER_OPTIONS_FRAME": r"AltinnIdProvider(?:Settings|Options)",
    "HANGFIRE_FRAME": r"Hangfire\.(?:AspNetCore|Dashboard|PostgreSql|BackgroundJob|JobStorage|Storage|Server)",
}


def details(text):
    return [k for k, pattern in DETAIL_RULES.items() if re.search(pattern, text, re.I)]


def report_details(label, text):
    hits = details(text)
    print(f"  {label} specific signatures: " + (", ".join(hits) if hits else "no known signature"))
    # Preserve proximity of exception type and specific signatures without
    # outputting message text. Group by recognized exception header only.
    header = re.compile(r"(?m)^\s*(?:--->\s*)?(?:[A-Za-z_][\w`+]*\.)*(?P<kind>InvalidOperationException|OptionsValidationException|ArgumentNullException|ArgumentException|ConfigurationErrorsException|AuthenticationException|HttpRequestException|NpgsqlException|PostgresException|RedisConnectionException|JobStorageException):")
    matches = list(header.finditer(text))
    seen = set()
    for i, m in enumerate(matches):
        end = min(matches[i+1].start() if i+1 < len(matches) else len(text), m.start()+10000)
        sig = tuple(details(text[m.start():end]))
        key = (m.group('kind'), sig)
        if key in seen: continue
        seen.add(key)
        if len(seen)>12: break
        print(f"  {label} exception block: {key[0]}; " + (", ".join(sig) if sig else "no known specific signature"))


def probe_config_profile(name, pod):
    cs = next((c for c in pod.get("status", {}).get("containerStatuses", []) if c.get("name") == CONTAINER), {})
    if "running" not in cs.get("state", {}):
        print("  Profile check: skipped (container not running)")
        return
    # No shell trace or environment dump. Only fixed markers are emitted by
    # the shell; all output is captured, then matched against an allowlist.
    script = r"""if [ "${ASPNETCORE_ENVIRONMENT:-}" = ScalewayPoc ]; then echo PROFILE_EXPECTED; else echo PROFILE_OTHER; fi
if [ -n "${DOTNET_ENVIRONMENT:-}" ]; then if [ "$DOTNET_ENVIRONMENT" = ScalewayPoc ]; then echo DOTNET_PROFILE_EXPECTED; else echo DOTNET_PROFILE_OTHER; fi; else echo DOTNET_PROFILE_UNSET; fi
if [ -s /app/appsettings.ScalewayPoc.json ]; then echo PROFILE_FILE_PRESENT; else echo PROFILE_FILE_NOT_FOUND; fi
if [ -s /app/appsettings.json ]; then echo BASE_FILE_PRESENT; else echo BASE_FILE_NOT_FOUND; fi
if [ -s /app/certs/postgresql-ca.pem ]; then echo CA_FILE_PRESENT; else echo CA_FILE_NOT_FOUND; fi"""
    r = kubectl("exec", name, "-c", CONTAINER, "--", "/bin/sh", "-c", script)
    if r.returncode:
        print("  Profile check: unavailable (shell missing, exec denied, or container restarted)")
        return
    allowed = {"PROFILE_EXPECTED", "PROFILE_OTHER", "DOTNET_PROFILE_EXPECTED", "DOTNET_PROFILE_OTHER", "DOTNET_PROFILE_UNSET", "PROFILE_FILE_PRESENT", "PROFILE_FILE_NOT_FOUND", "BASE_FILE_PRESENT", "BASE_FILE_NOT_FOUND", "CA_FILE_PRESENT", "CA_FILE_NOT_FOUND"}
    for marker in r.stdout.splitlines():
        if marker in allowed: print("  Profile check: " + marker)


def probe_http(name, pod):
    # Port-forward only to the named pod and localhost. No response headers,
    # bodies, redirect targets, URLs from logs or kubectl stderr are printed.
    # These GETs are limited to known health paths and one intentionally unmatched path.
    cs = next((c for c in pod.get("status", {}).get("containerStatuses", []) if c.get("name") == CONTAINER), {})
    if "running" not in cs.get("state", {}):
        print("  HTTP checks: skipped (container not running)")
        return
    try:
        ip = ipaddress.ip_address(pod.get("status", {}).get("podIP", ""))
    except ValueError:
        print("  HTTP checks: skipped (invalid pod IP)")
        return
    host = f"[{ip}]:2525" if ip.version == 6 else f"{ip}:2525"
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    proc = subprocess.Popen(["kubectl", "-n", NS, "port-forward", "--address=127.0.0.1", "pod/" + name, f"{port}:2525"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    def check(path, host_header):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=4)
        try:
            conn.request("GET", path, headers={"Host": host_header, "User-Agent": "kube-probe/1.36", "Accept": "*/*", "Connection": "close"})
            return str(conn.getresponse().status)
        except (OSError, http.client.HTTPException):
            return "unavailable"
        finally:
            conn.close()
    try:
        status = "unavailable"
        for _ in range(6):
            if proc.poll() is not None:
                break
            status = check("/healthz", host)
            if status != "unavailable":
                break
            time.sleep(1)
        print("  HTTP /healthz (pod Host): " + status)
        if status != "unavailable":
            print("  HTTP /health (pod Host): " + check("/health", host))
            print("  HTTP /healthz (localhost Host): " + check("/healthz", "localhost:2525"))
            print("  HTTP unmatched path (pod Host): " + check("/_portability_diagnostics_unmatched", host))
        else:
            print("  Additional HTTP checks skipped (port-forward or app unavailable)")
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)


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
        probe_config_profile(name, pod)
        probe_http(name, pod)
        for label, previous in (("Current logs", False), ("Previous logs", True)):
            args = ["logs", name, "-c", CONTAINER, "--tail=1000", "--limit-bytes=524288"]
            if previous: args.append("--previous")
            log = kubectl(*args)
            if log.returncode:
                print(f"  {label}: unavailable (no raw error emitted)")
            else:
                report_text(label, log.stdout)
                report_details(label, log.stdout)
    print("DIAGNOSTICS_COMPLETE (v4: profile presence, HTTP status and fixed exception signatures only)")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        print("Diagnostics failed (raw exception suppressed to protect credentials).", file=sys.stderr)
        sys.exit(1)
