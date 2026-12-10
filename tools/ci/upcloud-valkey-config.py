"""Validate private Valkey metadata and write protected connection files."""
import ipaddress
import json
import os
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit


def prepare(work):
    meta = json.loads((work / "valkey-service.json").read_text())
    user = json.loads((work / "valkey-user.json").read_text())
    if not (meta.get("title") == "altinn-corr-internal-poc-vk"
            and meta.get("type") == "valkey" and meta.get("state") == "running"
            and meta.get("properties", {}).get("public_access") is False):
        raise ValueError("Valkey service identity, running state or private access not confirmed")
    uri = urlsplit(meta["service_uri"])
    host, port = uri.hostname, uri.port
    if not (uri.scheme == "rediss" and host and re.fullmatch(r"[a-z0-9-]+\.db\.upclouddatabases\.com", host)
            and not host.startswith(("public-", "replica-")) and port and 1 <= port <= 65535):
        raise ValueError("Unexpected private TLS Valkey endpoint")
    if user.get("username") != "correspondence_app":
        raise ValueError("Unexpected Valkey application user")
    password = user["password"]
    # StackExchange.Redis configuration is comma separated. Fail closed for
    # ambiguous delimiters rather than silently altering the generated password.
    if not isinstance(password, str) or not password or any(c in password for c in ",\r\n\x00") or password != password.strip():
        raise ValueError("Valkey password cannot safely be represented in Redis connection configuration")
    config = f"{host}:{port},user=correspondence_app,password={password},ssl=true,sslHost={host},abortConnect=false"
    for name, value in {"VK_HOST":host, "VK_PORT":str(port), "VK_USER":"correspondence_app", "VK_PASSWORD":password, "redis-connection":config}.items():
        fd = os.open(work / name, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f: f.write(value)
    for value in (password,config):
        print("::add-mask::" + value.replace("%", "%25"))
    print("Private Valkey endpoint and dedicated runtime identity verified.")


if __name__ == "__main__":
    try:
        prepare(Path(os.environ["WORK"]))
    except (ValueError, KeyError, OSError, TypeError):
        print("Valkey discovery failed: verify service URI, private access and application user; no credentials logged.", file=sys.stderr)
        sys.exit(1)
