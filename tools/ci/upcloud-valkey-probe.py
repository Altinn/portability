"""Minimal RESP2 probe over hostname-verified TLS; no client install required."""
from pathlib import Path
import socket
import ssl
import sys
import uuid


def run():
    def read(name):
        return (Path("/probe") / name).read_text()
    host, port = read("VK_HOST"), int(read("VK_PORT"))
    context = ssl.create_default_context()
    key = "portability:probe:" + uuid.uuid4().hex
    with socket.create_connection((host, port), timeout=15) as raw:
        with context.wrap_socket(raw, server_hostname=host) as sock:
            print("TLS hostname and public CA verified: " + str(sock.version()), flush=True)
            stream = sock.makefile("rb")
            def command(*args):
                data = [str(a).encode() for a in args]
                sock.sendall(b"*%d\r\n" % len(data) + b"".join(b"$%d\r\n" % len(v) + v + b"\r\n" for v in data))
                line = stream.readline(65536)
                if not line.endswith(b"\r\n"):
                    raise RuntimeError("Incomplete RESP response")
                kind, value = line[:1], line[1:-2]
                if kind == b"-":
                    raise RuntimeError("Valkey command refused: " + str(args[0]))
                if kind == b"+": return value
                if kind == b":": return int(value)
                if kind == b"$":
                    n = int(value)
                    if n == -1: return None
                    if not 0 <= n <= 65536: raise RuntimeError("Unexpected response length")
                    data = stream.read(n + 2)
                    if len(data) != n+2 or not data.endswith(b"\r\n"): raise RuntimeError("Truncated bulk reply")
                    return data[:-2]
                raise RuntimeError("Unexpected response type")
            def expect(actual, expected, label):
                if actual != expected: raise RuntimeError(label + " failed")
                print(label + " OK", flush=True)
            expect(command("AUTH", read("VK_USER"), read("VK_PASSWORD")), b"OK", "AUTH")
            expect(command("PING"), b"PONG", "PING")
            try:
                expect(command("SET",key,"probe","EX",120,"NX"), b"OK", "SET with expiry")
                expect(command("GET",key), b"probe", "GET")
                expect(command("DEL",key), 1, "DELETE")
                expect(command("GET",key), None, "Verify deletion")
            finally:
                command("DEL",key)
    print("VALKEY_CONNECTIVITY_OK", flush=True)


if __name__ == "__main__":
    try: run()
    except Exception as exc:
        # Never dump a server response, connection URI or authentication values.
        print("Valkey probe failed: " + (str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__), file=sys.stderr)
        sys.exit(1)
