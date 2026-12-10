"""Run inside a disposable pod. Output only fixed markers, HTTP status and counts."""
import http.client
import json
import socket
import ssl
import sys
from pathlib import Path


def read(name):
    return (Path('/probe') / name).read_text()


def http_checks():
    host = 'correspondence.correspondence.svc.cluster.local'
    def get(path, check_json=False):
        conn = http.client.HTTPConnection(host, 80, timeout=10)
        try:
            conn.request('GET', path, headers={'Accept': 'application/json, */*', 'Connection': 'close'})
            r = conn.getresponse()
            print(f'HTTP {path}: {r.status}', flush=True)
            if check_json and r.status == 200:
                try:
                    doc = json.loads(r.read(2_000_001))
                    if isinstance(doc, dict) and ('openapi' in doc or 'swagger' in doc) and isinstance(doc.get('paths'), dict):
                        print(f'OPENAPI_PATH_COUNT={len(doc["paths"])}', flush=True)
                        return r.status, True
                except (ValueError, TypeError):
                    pass
            return r.status, False
        finally:
            conn.close()
    healthy = get('/healthz')[0] == 200
    ready = get('/health')[0] == 200
    swagger = False
    for path in ('/swagger/v1/swagger.json', '/openapi/v1.json', '/swagger/index.html'):
        status, valid = get(path, path.endswith('.json'))
        swagger |= valid
    print('OPENAPI_DOCUMENT_FOUND' if swagger else 'OPENAPI_NOT_CONFIRMED', flush=True)
    if not healthy or not ready:
        raise RuntimeError('HTTP health failed')
    print('INTERNAL_HTTP_OK', flush=True)


def valkey_checks():
    host, port = read('VK_HOST'), int(read('VK_PORT'))
    # Use exactly the CA provided to the app (and require a valid hostname).
    context = ssl.create_default_context(cafile='/probe/redis-ca.pem')
    with socket.create_connection((host, port), timeout=15) as raw:
        with context.wrap_socket(raw, server_hostname=host) as sock:
            stream = sock.makefile('rb')
            def command(*args):
                parts = [a.encode() for a in args]
                sock.sendall(b'*%d\r\n' % len(parts) + b''.join(b'$%d\r\n' % len(v) + v + b'\r\n' for v in parts))
                return stream.readline(4096)
            if command('AUTH', read('VK_USER'), read('VK_PASSWORD')) != b'+OK\r\n':
                raise RuntimeError('Valkey AUTH failed')
            if command('PING') != b'+PONG\r\n':
                raise RuntimeError('Valkey PING failed')
    print('VALKEY_RUNTIME_TLS_AUTH_PING_OK', flush=True)


if __name__ == '__main__':
    try:
        {'http': http_checks, 'valkey': valkey_checks}[sys.argv[1]]()
    except Exception as exc:
        print('PROBE_FAILED: ' + type(exc).__name__, flush=True)
        sys.exit(1)
