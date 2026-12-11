"""Read-only application validation, except for disposable Kubernetes probe resources."""
import base64
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

WORK = Path(os.environ['WORK'])
NS = os.environ['NS']
APP_NS = 'correspondence'
LABEL = 'app.kubernetes.io/name=correspondence,app.kubernetes.io/managed-by=terraform'
HERE = Path(__file__).resolve().parent


def need(condition, message):
    if not condition:
        raise RuntimeError(message)


def kube(*args, data=None, optional=False):
    r = subprocess.run(['kubectl', '--request-timeout=30s', *args], input=json.dumps(data) if data is not None else None, capture_output=True, text=True, timeout=45)
    if r.returncode and not optional:
        raise RuntimeError('Kubernetes operation failed: ' + args[0])
    return r.stdout if r.returncode == 0 else None


def obj(*args):
    return json.loads(kube(*args, '-o', 'json'))


def snapshot(cfg):
    d = obj('-n', APP_NS, 'get', 'deployment', 'correspondence')
    st = d['status']
    need(d['spec']['replicas']==1 and st.get('observedGeneration')==d['metadata']['generation'] and all(st.get(k)==1 for k in ('replicas','updatedReplicas','readyReplicas','availableReplicas')), 'Deployment not fully available')
    template = d['spec']['template']['spec']
    container = next(c for c in template['containers'] if c['name']=='correspondence')
    need(container['image']==cfg['image'], 'Deployment image differs from approved digest')
    env = {x['name']:x for x in container['env']}
    for key, val in cfg['environment_variables'].items():
        need(env.get(key,{}).get('value')==val, 'Deployment public configuration mismatch')
    for key in cfg['secret_environment_variables']:
        ref = env.get(key,{}).get('valueFrom',{}).get('secretKeyRef',{})
        need(ref.get('name')=='correspondence-environment' and ref.get('key')==key, 'Deployment secret reference mismatch')
    # Read only; never print secret values or include them in artifacts.
    secret = obj('-n', APP_NS, 'get', 'secret', 'correspondence-environment')['data']
    need(set(secret)==set(cfg['secret_environment_variables']), 'Deployed secret keys differ from intended configuration')
    need(all(base64.b64decode(secret[k]).decode()==v for k,v in cfg['secret_environment_variables'].items()), 'Deployed secret values differ from intended configuration')
    svc = obj('-n', APP_NS, 'get', 'service', 'correspondence')['spec']
    need(svc['type']=='ClusterIP' and not svc.get('externalIPs') and any(x['port']==80 for x in svc['ports']), 'Expected private ClusterIP service missing')
    pods = [p for p in obj('-n', APP_NS, 'get', 'pods', '-l', LABEL)['items'] if not p['metadata'].get('deletionTimestamp')]
    need(len(pods)==1, 'Expected one active Correspondence pod')
    p=pods[0]
    cs=next(c for c in p['status']['containerStatuses'] if c['name']=='correspondence')
    need(cs['ready'] and cs.get('started') and 'running' in cs['state'] and p['status']['phase']=='Running', 'Application pod not ready/running')
    ca=next((c for c in p['status'].get('initContainerStatuses',[]) if c['name']=='prepare-postgresql-ca'),{})
    need(ca.get('state',{}).get('terminated',{}).get('exitCode')==0, 'PostgreSQL CA init not successful')
    print('DEPLOYMENT_READY_IMAGE_CONFIG_OK; replicas=1; restarts='+str(cs['restartCount']), flush=True)
    print('POSTGRES_CA_INIT_OK; S3_AND_VALKEY_CONFIG_MATCH', flush=True)
    return p['metadata']['uid'], cs['restartCount'], p['metadata']['name']


def create(kind, name, **fields):
    kube('create','-f','-', data={'apiVersion':'v1','kind':kind,'metadata':{'name':name,**({'namespace':NS} if kind!='Namespace' else {})},**fields})


def secret(name, fields):
    create('Secret',name,type='Opaque',stringData=fields)


def run_probes(cfg):
    need(re.fullmatch(r'corr-func-[0-9]+-[0-9]+', NS), 'Unexpected probe namespace')
    need(not kube('get','namespace',NS, '-o','name', optional=True), 'Probe namespace already exists')
    # Marker before creation so the always() cleanup can run after a lost response.
    (WORK/'namespace-created').touch()
    create('Namespace',NS)
    secrets=cfg['secret_environment_variables']
    def read(name): return (WORK/name).read_text().strip()
    # Password is a 64-hex value, validated by the existing config generator.
    match=re.fullmatch(r'Host=[^;]+;Port=[0-9]+;Database=correspondence;Username=correspondence_app;Password=([a-fA-F0-9]{64});SSL Mode=VerifyFull;Root Certificate=/app/certs/postgresql-ca.pem',secrets['DatabaseOptions__ConnectionString'])
    need(match is not None,'Unexpected generated DB connection string format')
    secret('pg-probe',{'PGHOST':read('PGHOST'),'PGPORT':read('PGPORT'),'PGPASSWORD':match[1],'ca.crt':secrets['DatabaseOptions__SslRootCertificatePem']})
    secret('vk-probe',{**{k:read(k) for k in ('VK_HOST','VK_PORT','VK_USER','VK_PASSWORD')},'redis-ca.pem':secrets['GeneralSettings__RedisCaPem']})
    secret('s3-probe',{'endpoint':read('app-endpoint'),'bucket':read('app-bucket'),'region':read('app-region'),'access':secrets['AttachmentStorageOptions__S3AccessKey'],'secret':secrets['AttachmentStorageOptions__S3SecretKey']})
    create('ConfigMap','probe-code',data={'probe.py':(HERE/'upcloud-functional-probe.py').read_text(),'probe.sql':(HERE/'upcloud-functional-validation.sql').read_text()})
    def container(name,image,uid,cmd,secret_name=None,code=False):
        mounts=[]
        if secret_name: mounts.append({'name':secret_name,'mountPath':'/probe','readOnly':True})
        if code: mounts.append({'name':'code','mountPath':'/code','readOnly':True})
        return {'name':name,'image':image,'imagePullPolicy':'IfNotPresent','command':cmd,'securityContext':{'runAsNonRoot':True,'runAsUser':uid,'allowPrivilegeEscalation':False,'capabilities':{'drop':['ALL']}},'resources':{'requests':{'cpu':'50m','memory':'64Mi'},'limits':{'cpu':'500m','memory':'512Mi'}},'volumeMounts':mounts}
    pg='''set -eu
export PGHOST="$(cat /probe/PGHOST)" PGPORT="$(cat /probe/PGPORT)" PGPASSWORD="$(cat /probe/PGPASSWORD)"
export PGUSER=correspondence_app PGDATABASE=correspondence PGSSLMODE=verify-full PGSSLROOTCERT=/probe/ca.crt PGCONNECT_TIMEOUT=10
export PGOPTIONS='-c default_transaction_read_only=on -c statement_timeout=30000 -c lock_timeout=5000 -c application_name=portability-functional-probe'
if ! psql -XAtq -v ON_ERROR_STOP=1 -f /code/probe.sql 2>/tmp/pg-error; then echo DB_PROBE_FAILED; exit 1; fi
echo DB_READ_ONLY_PROBE_OK'''
    s3='''set -eu
umask 077
export HOME=/tmp AWS_CONFIG_FILE=/tmp/aws-config AWS_PAGER='' AWS_EC2_METADATA_DISABLED=true AWS_REQUEST_CHECKSUM_CALCULATION=when_required AWS_RESPONSE_CHECKSUM_VALIDATION=when_required AWS_MAX_ATTEMPTS=2
export AWS_ACCESS_KEY_ID="$(cat /probe/access)" AWS_SECRET_ACCESS_KEY="$(cat /probe/secret)" AWS_DEFAULT_REGION="$(cat /probe/region)"
printf '[default]\\ns3 =\\n    addressing_style = path\\n' > "$AWS_CONFIG_FILE"
if aws --no-cli-pager --endpoint-url "$(cat /probe/endpoint)" --cli-connect-timeout 10 --cli-read-timeout 20 s3api list-objects-v2 --bucket "$(cat /probe/bucket)" --max-keys 1 --no-paginate >/dev/null 2>/tmp/s3-error; then echo S3_RUNTIME_LIST_OK; else echo S3_RUNTIME_LIST_FAILED; exit 1; fi'''
    create('Pod','functional-validation',spec={'restartPolicy':'Never','activeDeadlineSeconds':240,'automountServiceAccountToken':False,'securityContext':{'seccompProfile':{'type':'RuntimeDefault'}},'containers':[
        container('postgres','postgres:17-bookworm',999,['/bin/sh','-ec',pg],'pg-probe',True),
        container('http','python:3.13-slim-bookworm',10001,['python','/code/probe.py','http'],code=True),
        container('valkey','python:3.13-slim-bookworm',10001,['python','/code/probe.py','valkey'],'vk-probe',True),
        container('s3','amazon/aws-cli:2.31.16',10001,['/bin/bash','-ec',s3],'s3-probe')], 'volumes':[{'name':s,'secret':{'secretName':s}} for s in ('pg-probe','vk-probe','s3-probe')]+[{'name':'code','configMap':{'name':'probe-code'}}]})
    deadline=time.monotonic()+270
    while time.monotonic()<deadline:
        p=obj('-n',NS,'get','pod','functional-validation')
        if p['status']['phase'] in ('Succeeded','Failed'): break
        time.sleep(5)
    logs={}
    for name in ('postgres','http','valkey','s3'):
        raw=kube('-n',NS,'logs','functional-validation','-c',name,optional=True) or ''
        # Only fixed, reviewed markers and numeric values may reach the runner log.
        allowed=re.compile(r'(?:DB_(?:IDENTITY_OK|TLS_OK|REQUIRED_EXTENSIONS|OTHER_ROLE_SESSIONS|APP_OWNED_SCHEMAS|APP_OWNED_TABLES|HANGFIRE_TABLES|EF_HISTORY_TABLES|EF_HISTORY_ROWS)=\d+|DB_TLS_VERSION=TLSv1\.[23]|DB_READ_ONLY_PROBE_OK|DB_PROBE_FAILED|HTTP (?:/healthz|/health|/swagger/v1/swagger\.json|/openapi/v1\.json|/swagger/index\.html): [1-5]\d\d|OPENAPI_PATH_COUNT=\d+|OPENAPI_DOCUMENT_FOUND|OPENAPI_NOT_CONFIRMED|INTERNAL_HTTP_OK|VALKEY_RUNTIME_TLS_AUTH_PING_OK|S3_RUNTIME_LIST_(?:OK|FAILED)|PROBE_FAILED: [A-Za-z][A-Za-z0-9_]{0,60})')
        lines=[s for s in raw.splitlines() if allowed.fullmatch(s)]
        logs[name]=lines
        print('Probe '+name+':',flush=True)
        for line in lines: print('  '+line,flush=True)
    need(p['status']['phase']=='Succeeded','One or more probe containers failed or timed out')
    for name,marker in [('postgres','DB_READ_ONLY_PROBE_OK'),('http','INTERNAL_HTTP_OK'),('valkey','VALKEY_RUNTIME_TLS_AUTH_PING_OK'),('s3','S3_RUNTIME_LIST_OK')]:
        need(marker in logs[name],'Missing success marker: '+name)
    db=logs['postgres']
    need(all(x in db for x in ('DB_IDENTITY_OK=1','DB_TLS_OK=1','DB_REQUIRED_EXTENSIONS=4')),'Database identity, TLS or extension check failed')
    def values(key): return [int(s.split('=')[1]) for s in db if s.startswith(key+'=')]
    need(sum(values('DB_EF_HISTORY_ROWS'))>0 and sum(values('DB_EF_HISTORY_TABLES'))>0,'No EF migration history evidence; inspect migration configuration')
    need(sum(values('DB_APP_OWNED_TABLES'))>0,'No application-owned tables found')
    need(sum(values('DB_HANGFIRE_TABLES'))>0,'No tables found in default Hangfire schema; inspect schema configuration')
    print('DB_MIGRATION_HISTORY_AND_HANGFIRE_SCHEMA_PRESENT (not exact migration-set verification)',flush=True)


def metrics(pod):
    result=kube('get','--raw',f'/apis/metrics.k8s.io/v1beta1/namespaces/{APP_NS}/pods/{pod}',optional=True)
    if result:
        try:
            item=next(c for c in json.loads(result)['containers'] if c['name']=='correspondence')
            cpu,mem=item['usage']['cpu'],item['usage']['memory']
            if all(re.fullmatch(r'\d+(?:\.\d+)?(?:n|u|m|Ki|Mi|Gi|K|M|G)?',v) for v in (cpu,mem)):
                print(f'APP_METRICS cpu={cpu} memory={mem}',flush=True); return
        except (ValueError,KeyError,StopIteration,TypeError): pass
    print('APP_METRICS_NOT_AVAILABLE (optional)',flush=True)


def main():
    cfg=json.loads((WORK/'app.tfvars.json').read_text())
    need(cfg['application_mode']=='correspondence','Expected Correspondence mode')
    before=snapshot(cfg)
    run_probes(cfg)
    print('Observing application stability for 60 seconds.',flush=True)
    time.sleep(60)
    after=snapshot(cfg)
    need(before[:2]==after[:2],'Application pod replaced or restarted during observation')
    metrics(after[2])
    print('APP_STABILITY_60S_OK',flush=True)
    print('APP_S3_VALKEY_BUSINESS_OPERATIONS_NOT_TESTED',flush=True)
    print('INTERNAL_FUNCTIONAL_BASELINE_OK',flush=True)


if __name__=='__main__':
    try: main()
    except RuntimeError as e:
        print('VALIDATION_FAILED: '+str(e),file=sys.stderr); sys.exit(1)
    except Exception as e:
        print('VALIDATION_FAILED: '+type(e).__name__,file=sys.stderr); sys.exit(1)
