"""Validate public-access inputs, protect the isolated plan, and verify live LB policy.
No application credentials or HTTP response bodies are printed.
"""
import base64
import ipaddress
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import uuid

DENIED = b"CORRESPONDENCE_POC_ACCESS_DENIED"
ADDRESS = "kubernetes_service_v1.public[0]"
SERVICE = "correspondence-public"
ANNOTATION = "service.beta.kubernetes.io/upcloud-load-balancer-id"
HOST_PATTERN = re.compile(r"lb-([0-9a-f]{32})-[0-9]+\.upcloudlb\.com")

HEALTH_PATHS = ("/healthz", "/health")
API_PATHS = {'GET': ['^/correspondence/api/v1/correspondence$', '^/correspondence/api/v1/correspondence/[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}(/(details|content))?$', '^/correspondence/api/v1/correspondence/[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}/attachment/[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}/download$', '^/correspondence/api/v1/attachment/[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}(/(details|download))?$'], 'POST': ['^/correspondence/api/v1/correspondence(/upload)?$', '^/correspondence/api/v1/correspondence/[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}/(markasread|confirm)$', '^/correspondence/api/v1/attachment$', '^/correspondence/api/v1/attachment/[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}/upload$'], 'DELETE': ['^/correspondence/api/v1/correspondence/[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}/purge$']}
API_PROBE_PATH = "/correspondence/api/v1/correspondence/00000000-0000-0000-0000-000000000001/details"


def fail(message):
    raise SystemExit(message)


def approved_cidrs(raw):
    values = [x.strip() for x in raw.split(",") if x.strip()]
    if not 1 <= len(values) <= 10:
        fail("Set UPCLOUD_PUBLIC_ALLOWED_CIDRS to 1-10 comma-separated public IPv4 /32 addresses.")
    result = []
    for value in values:
        try:
            net = ipaddress.IPv4Network(value, strict=True)
        except ValueError:
            fail("Allowlist must contain valid public IPv4 /32 CIDRs.")
        ip = net.network_address
        if net.prefixlen != 32 or not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_loopback or ip.is_unspecified:
            fail("Only globally routable unicast IPv4 /32 addresses are permitted.")
        if str(net) not in result:
            result.append(str(net))
    return sorted(result)


def bool_input(name):
    raw = os.environ.get(name, "").strip().lower()
    if raw not in ("", "false", "true"):
        fail(f"{name} must be true or false (unset defaults to false).")
    return raw == "true"


def source_restricted(allow_all, api_enabled, api_allow_all):
    return not allow_all or (api_enabled and not api_allow_all)


def prepare():
    work = Path(os.environ["WORK"])
    action = os.environ["TF_ACTION"]
    allow_all = api_enabled = api_allow_all = False
    allow = []
    if action in ("plan", "apply"):
        allow_all = bool_input("ALLOW_ALL")
        api_enabled = bool_input("ENABLE_API")
        if api_enabled and not bool_input("TEST_CONFIG_CONFIRMED"):
            fail("API access requires explicit approval of test configuration and synthetic test data.")
        api_allow_all = bool_input("API_ALLOW_ALL") and api_enabled
        if api_allow_all and not allow_all:
            fail("Public API mode requires UPCLOUD_PUBLIC_ALLOW_ALL=true.")
        if api_allow_all and not bool_input("PUBLIC_API_CONFIRMED"):
            fail("Public API mode requires explicit approval of internet exposure and review of authentication/authorization on every exposed route.")
        if source_restricted(allow_all, api_enabled, api_allow_all):
            allow = approved_cidrs(os.environ.get("ALLOWED_CIDRS", ""))
    data = {"kubeconfig_path": os.environ["KUBECONFIG"], "cluster_id": (work / "cluster-id").read_text().strip(),
            "enable_public_access": action in ("plan", "apply"), "allowed_cidrs": allow,
            "allow_all": allow_all, "enable_api": api_enabled, "api_allow_all": api_allow_all}
    (work / "public.tfvars.json").write_text(json.dumps(data))
    if action in ("plan", "apply"):
        print("Public IPv4 health access." if allow_all else "Restricted health access.")
        print(f"Functional API access: {'public IPv4' if api_allow_all else 'IP-restricted' if api_enabled else 'disabled'}; {len(allow)} effective approved IPv4 addresses.")
    else:
        print("Operation uses persisted policy, not current environment inputs.")


def guard_plan():
    plan = json.load(sys.stdin)
    action = os.environ["TF_ACTION"]
    allowed = {("no-op",), ("delete",)} if action == "destroy" else {("no-op",), ("create",), ("update",)}
    for r in plan.get("resource_changes", []):
        if r.get("mode") != "managed" or r.get("address") != ADDRESS or tuple(r["change"]["actions"]) not in allowed:
            fail("Blocked unexpected resource or action in public-access plan.")
        if action != "destroy":
            after = r["change"].get("after") or {}
            annotation = after["metadata"][0]["annotations"]["service.beta.kubernetes.io/upcloud-load-balancer-config"]
            config = json.loads(annotation)
            frontends = config["frontends"]
            if len(frontends) != 1 or frontends[0]["name"] != "https" or frontends[0]["port"] != 443 or frontends[0]["mode"] != "http" or frontends[0]["networks"] != [{"name": "public-IPv4"}]:
                fail("Blocked unexpected public frontend configuration.")
            vars_ = json.loads((Path(os.environ["WORK"]) / "public.tfvars.json").read_text())
            validate_persisted_policy(frontends[0]["rules"], vars_["allowed_cidrs"], vars_["allow_all"], vars_["enable_api"], vars_["api_allow_all"])
    print("PUBLIC_PLAN_SCOPE_OK")


def call(args, timeout=40):
    return subprocess.run(args, capture_output=True, timeout=timeout, check=True).stdout


def service():
    return json.loads(call(["kubectl", "-n", "correspondence", "get", "service", SERVICE, "-o", "json"]))


def api_lb(lb_id):
    # Token is not logged. No stderr or response is forwarded on failure.
    return json.loads(call(["curl", "--fail", "--silent", "--show-error", "--max-time", "30",
        "-H", "Authorization: Bearer " + os.environ["UPCLOUD_TOKEN"],
        os.environ["API"] + "/load-balancer/" + lb_id]))


def normalized_rule(rule):
    # Compare policy semantics, not timestamps or optional default flags.
    matchers = []
    for m in rule["matchers"]:
        t = m["type"]
        p = m["match_" + t]
        if t == "src_ip":
            v = str(ipaddress.ip_network(p["value"], strict=False))
            details = (v,)
        elif t == "path":
            details = (p["method"], p["value"], p.get("ignore_case", False))
        elif t == "http_method":
            details = (p["value"],)
        else:
            fail("Unexpected LB rule matcher type.")
        matchers.append((t, m.get("inverse", False), details))
    actions = []
    for a in rule["actions"]:
        if a["type"] != "http_return":
            fail("Unexpected LB action type.")
        p = a["action_http_return"]
        actions.append((a["type"], int(p["status"]), p["content_type"], base64.b64decode(p["payload"], validate=True)))
    return (rule["name"], int(rule["priority"]), rule.get("matching_condition", "and"), tuple(sorted(matchers)), tuple(actions))


def intended_rules(allow, allow_all, api_enabled, api_allow_all=False):
    action = [{"type": "http_return", "action_http_return": {
        "status": 403, "content_type": "text/plain", "payload": base64.b64encode(DENIED).decode()}}]
    def rule(name, priority, matchers):
        return {"name": name, "priority": priority, "matching_condition": "and",
                "matchers": matchers, "actions": action}
    def path(value, method="exact"):
        return {"type": "path", "inverse": True, "match_path": {"method": method, "value": value, "ignore_case": False}}
    def method(value, inverse=True):
        return {"type": "http_method", "inverse": inverse, "match_http_method": {"value": value}}
    rules = []
    if source_restricted(allow_all, api_enabled, api_allow_all):
        matchers = [{"type": "src_ip", "inverse": True, "match_src_ip": {"value": cidr}} for cidr in allow]
        if allow_all:
            matchers += [path(p) for p in HEALTH_PATHS]
        rules.append(rule("deny-unapproved-source", 100, matchers))
    if not api_enabled:
        rules.extend([rule("deny-non-health-path", 90, [path(p) for p in HEALTH_PATHS]),
                      rule("deny-non-get", 80, [method("GET")])])
    else:
        rules.append(rule("deny-unlisted-method", 90, [method(m) for m in sorted(API_PATHS)]))
        for m, paths in API_PATHS.items():
            matchers = [method(m, False)] + [path(p, "regexp") for p in paths]
            if m == "GET":
                matchers += [path(p) for p in HEALTH_PATHS]
            rules.append(rule(f"deny-{m.lower()}-path", 80, matchers))
    return rules


def validate_persisted_policy(expected, allow, allow_all, api_enabled, api_allow_all=False):
    if type(allow_all) is not bool or type(api_enabled) is not bool or type(api_allow_all) is not bool or not isinstance(allow, list) or not isinstance(expected, list) or not expected:
        fail("Public access state has no valid active policy.")
    if api_allow_all and not (allow_all and api_enabled):
        fail("Invalid persisted public API mode.")
    if source_restricted(allow_all, api_enabled, api_allow_all) != bool(allow):
        fail("Restricted mode must have approved sources; fully public mode must not.")
    if allow and approved_cidrs(",".join(allow)) != sorted(allow):
        fail("State allowlist is invalid.")
    if sorted(map(normalized_rule, expected)) != sorted(map(normalized_rule, intended_rules(allow, allow_all, api_enabled, api_allow_all))):
        fail("Stored policy differs from the mandatory access policy; review immediately.")


def policy_matches(lb, expected, hostname, lb_id):
    if lb.get("uuid") != lb_id or lb.get("zone") != "fi-hel1" or lb.get("name") != "altinn-corr-poc-public":
        return False
    if lb.get("dns_name") != hostname or lb.get("operational_state") != "running":
        return False
    frontends = lb.get("frontends", [])
    if len(frontends) != 1:
        return False
    f = frontends[0]
    if f.get("name") != "https" or f.get("port") != 443 or f.get("mode") != "http" or f.get("default_backend") != "https":
        return False
    if {n.get("name") for n in f.get("networks", [])} != {"public-IPv4"} or not f.get("tls_configs"):
        return False
    if not any(n.get("name") == "public-IPv4" and n.get("type") == "public" and n.get("family") == "IPv4" for n in lb.get("networks", [])):
        return False
    return sorted(normalized_rule(r) for r in f.get("rules", [])) == sorted(normalized_rule(r) for r in expected)


def request(host, path, method="GET"):
    work = Path(os.environ["WORK"])
    body = work / "http-response.bin"
    body.unlink(missing_ok=True)
    # Normal public CA and hostname validation. No redirects, auth, cookies, proxy or insecure flag.
    result = subprocess.run(["curl", "-4", "--noproxy", "*", "--silent", "--show-error", "--max-time", "10",
        "--max-filesize", "65536", "--output", str(body), "--write-out", "%{http_code}", "--request", method,
        "https://" + host + path], capture_output=True, timeout=15)
    code = result.stdout.decode(errors="replace").strip()
    data = body.read_bytes() if body.exists() else b""
    body.unlink(missing_ok=True)
    if result.returncode:
        return None, False
    return int(code) if code.isdigit() else None, data.strip() == DENIED


def verify():
    work = Path(os.environ["WORK"])
    expected = json.loads((work / "expected-rules.json").read_text())
    allow = json.loads((work / "allowed.json").read_text())
    mode = json.loads((work / "mode.json").read_text())
    allow_all, api_enabled = mode["allow_all"], mode["api_enabled"]
    api_allow_all = mode.get("api_allow_all", False)
    validate_persisted_policy(expected, allow, allow_all, api_enabled, api_allow_all)
    svc = service()
    if svc["spec"]["type"] != "LoadBalancer" or len(svc["spec"]["ports"]) != 1:
        fail("Unexpected Kubernetes Service type or ports.")
    port = svc["spec"]["ports"][0]
    if port["port"] != 443 or str(port["targetPort"]) != "2525" or port["name"] != "https":
        fail("Unexpected public service port mapping.")
    selector = svc["spec"].get("selector", {})
    if selector != {"app.kubernetes.io/managed-by": "terraform", "app.kubernetes.io/name": "correspondence"}:
        fail("Unexpected public service selector.")
    entries = svc.get("status", {}).get("loadBalancer", {}).get("ingress", [])
    if len(entries) != 1:
        fail("Expected one UpCloud hostname; check provisioning status.")
    hostname = entries[0].get("hostname", "")
    if not re.fullmatch(r"lb-[a-z0-9-]+\.upcloudlb\.com", hostname):
        fail("Expected an UpCloud-generated hostname; no HTTP request sent.")
    lb_id = svc.get("metadata", {}).get("annotations", {}).get(ANNOTATION)
    if not lb_id:
        m = HOST_PATTERN.fullmatch(hostname)
        if not m:
            fail("Unable to identify load balancer UUID from Service.")
        lb_id = str(uuid.UUID(hex=m.group(1)))
    try:
        lb_id = str(uuid.UUID(lb_id))
    except ValueError:
        fail("Invalid load balancer ID.")
    for attempt in range(36):
        try:
            if policy_matches(api_lb(lb_id), expected, hostname, lb_id):
                break
        except (subprocess.SubprocessError, ValueError, KeyError, TypeError):
            pass
        if attempt == 35:
            fail("PUBLIC_POLICY_NOT_VERIFIED. Do not use endpoint; review UpCloud or run destroy immediately.")
        time.sleep(10)
    print("PUBLIC_LB_POLICY_READBACK_OK")
    runner_approved = False
    if allow:
        runner = call(["curl", "-4", "--noproxy", "*", "--fail", "--silent", "--max-time", "15", "https://api.ipify.org"]).decode().strip()
        runner_approved = str(ipaddress.IPv4Address(runner)) + "/32" in allow
    runner_health = allow_all or runner_approved
    for attempt in range(36):
        code, denied = request(hostname, "/healthz")
        if (runner_health and code == 200) or (not runner_health and code == 403 and denied):
            break
        if not runner_health and code is not None and 200 <= code < 400:
            fail("UNAPPROVED_SOURCE_NOT_BLOCKED. Revert/destroy immediately.")
        if attempt == 35:
            fail("Health HTTPS verification inconclusive; inspect LB and restore safe policy.")
        time.sleep(10)
    if runner_health:
        if request(hostname, "/health")[0] != 200:
            fail("External /health did not return HTTP 200.")
        print("EXTERNAL_HEALTH_OK (both paths)")
    else:
        print("EXTERNAL_UNAPPROVED_SOURCE_DENIED (HTTP 403; verified policy marker)")
        print("POSITIVE_HEALTH_TEST_REQUIRED_FROM_APPROVED_CLIENT")
    for path, method in [("/", "GET"), ("/hangfire", "GET"), ("/correspondence/api/v1/swagger/index.html", "GET"),
                         ("/correspondence/api/v1/statistics", "GET"), ("/healthz", "POST"), ("/health", "DELETE"),
                         ("/correspondence/api/v1/correspondence/admin", "GET")]:
        if request(hostname, path, method) != (403, True):
            fail("Blocked path or method not rejected by LB. Revert/destroy immediately.")
    print("EXTERNAL_ADMIN_PATHS_AND_DISALLOWED_METHODS_DENIED")
    code, denied = request(hostname, API_PROBE_PATH)
    if not api_enabled or not (api_allow_all or runner_approved):
        if (code, denied) != (403, True):
            fail("API access from unapproved source not blocked. Revert/destroy immediately.")
        print("EXTERNAL_API_DENIED_BY_LB")
        if api_enabled:
            print("APPROVED_CLIENT_AUTH_TEST_REQUIRED")
    else:
        if code not in (401, 403) or denied:
            fail("Approved runner did not receive application-level unauthenticated rejection; review routing/authentication.")
        print("PUBLIC_RUNNER_UNAUTHENTICATED_API_REJECTED" if api_allow_all else "APPROVED_RUNNER_UNAUTHENTICATED_API_REJECTED")
    if api_allow_all:
        print("PUBLIC_IPV4_API_MODE_VERIFIED")
    print("PUBLIC_API_MODE_POLICY_VERIFIED" if api_enabled else "HEALTH_ONLY_POLICY_VERIFIED")
    print("PUBLIC_HTTPS_URL=https://" + hostname)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write("## Correspondence external access\n\n")
            f.write(f"- https://{hostname}/healthz\n- https://{hostname}/health\n")
            f.write("- TLS and live policy verified.\n")
            f.write("- Public IPv4 health endpoints.\n" if allow_all else "- IP-restricted health endpoints.\n")
            f.write("- Functional API enabled for all public IPv4 sources; unauthenticated probe rejected; authenticated tests remain required.\n" if api_allow_all else "- Functional API enabled for approved IPv4 sources only; approved-client authentication and business tests remain required.\n" if api_enabled else "- Health-only mode; all API routes blocked.\n")


if __name__ == "__main__":
    actions = {"prepare": prepare, "guard-plan": guard_plan, "verify": verify}
    try:
        actions[sys.argv[1]]()
    except (subprocess.SubprocessError, ValueError, KeyError, TypeError, OSError):
        fail("Public access operation failed; no raw command output or response bodies logged. Review the service and LB; destroy if policy is not verified.")
