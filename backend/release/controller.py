"""Operator commands. Fixed instance paths, loopback binding, no product data."""
from pathlib import Path
from contextlib import contextmanager
import os,json,fcntl,subprocess,shlex,time,signal,socket,hashlib,tarfile,tempfile,shutil,sys
from uuid import uuid4
import httpx
from backend.config import ROOT
from backend.release.config import ReleaseConfig
from backend.release.auth import AccessStore

@contextmanager
def control(root):
    root=Path(root).resolve()
    with (root/'control.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX);yield

def write(path,value):
    tmp=path.with_suffix(path.suffix+'.tmp');tmp.write_text(json.dumps(value,indent=2));tmp.chmod(0o600);tmp.replace(path)

def init(root,port,rag,synthetic=False,fake=False):
    root=Path(root).resolve();rag=Path(rag).resolve()
    if root==ROOT or root.is_relative_to(ROOT) or root==Path.home():raise ValueError('Use a new private directory outside the project')
    if root.exists() and any(root.iterdir()):raise ValueError('Initialization requires a new empty directory')
    if fake and not synthetic:raise ValueError('A fake provider requires explicit synthetic mode')
    if not (rag/'manifest.json').is_file() or rag.is_relative_to(ROOT/'data'):raise ValueError('Use an isolated public-only knowledge index')
    root.mkdir(parents=True,exist_ok=True,mode=0o700);root.chmod(0o700)
    for sub in ('private','data','logs','backups','releases','toolchains','public','tmp'):(root/sub).mkdir(mode=0o700)
    shutil.copytree(rag,root/'public/rag')
    # Bootstrap config is not runnable until a versioned build has been staged.
    value=dict(schema=1,product='lucky-private-instance',instance_id=str(uuid4()),port=port,
        source=str(ROOT),python=str(ROOT/'.venv-2/bin/python'),frontend=str(root/'unbuilt'),rag=str(root/'public/rag'),synthetic=synthetic,fake=fake)
    write(root/'instance.json',value);cfg=ReleaseConfig.read(root);AccessStore(cfg.access)
    from backend.release.operations import key
    key(cfg);setup_link(cfg)
    return cfg

def setup_link(cfg):
    access=AccessStore(cfg.access)
    if access.configured():raise ValueError('Owner already configured; use login or explicit local password reset')
    value=access.setup_link(f'http://127.0.0.1:{cfg.port}');p=cfg.root/'private/setup-link.txt';p.write_text(value+'\n');p.chmod(0o600)
    return p

def stage(cfg,ref='HEAD',label=None):
    commit=subprocess.check_output(['git','rev-parse',ref+'^{commit}'],cwd=ROOT,text=True).strip()
    rid=commit[:12]+'-'+str(time.time_ns())[-8:];folder=cfg.root/'releases'/rid;folder.mkdir(mode=0o700);source=folder/'code';source.mkdir()
    package=folder/'source.tar';subprocess.run(['git','archive','--format=tar','--output='+str(package),commit],cwd=ROOT,check=True)
    with tarfile.open(package) as archive:archive.extractall(source,filter='data')
    if not (source/'backend/release/serve.py').is_file():raise ValueError('This ref has no protected release entrypoint; never downgrade to an unauthenticated server')
    python=cfg.root/'toolchains/python/bin/python'
    if not python.exists():
        # Reflink clone, never hardlink, so releases cannot mutate the old venv.
        subprocess.run(['cp','-a','--reflink=auto',str(ROOT/'.venv-2'),str(cfg.root/'toolchains/python')],check=True)
    env={k:v for k,v in os.environ.items() if not any(word in k.upper() for word in ('KEY','TOKEN','SECRET','PASSWORD'))}
    env['PYTHONDONTWRITEBYTECODE']='1';subprocess.run([str(python),'-m','pip','check'],env=env,check=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    verify_dependencies(python,source)
    node=ROOT/'.tools/node-v22.23.3-linux-x64/bin';env['PATH']=str(node)+':'+os.environ.get('PATH','')
    front=source/'frontend';log=(folder/'build.log').open('w')
    try:
        for args in (['npm','ci','--ignore-scripts','--no-audit','--no-fund'],['npm','run','build']):subprocess.run(args,cwd=front,env=env,check=True,stdout=log,stderr=subprocess.STDOUT)
    finally:log.close()
    if not (front/'dist/index.html').is_file():raise ValueError('Frontend build failed')
    hashes={str(p.relative_to(source)):hashlib.sha256(p.read_bytes()).hexdigest() for p in source.rglob('*') if p.is_file() and not any(x in p.parts for x in ('node_modules','__pycache__'))}
    write(folder/'manifest.json',dict(protocol='lucky-protected-v1',commit=commit,release_id=rid,label=label,source_sha256=hashes,python=str(python)))
    return rid

def verify_dependencies(python,source):
    script="import importlib.metadata as m,json; print(json.dumps({d.metadata['Name'].lower().replace('_','-'):d.version for d in m.distributions()}))"
    installed=json.loads(subprocess.check_output([str(python),'-B','-c',script],text=True))
    for line in (source/'requirements-release.lock.txt').read_text().splitlines():
        if not line or line.startswith(('#','--')):continue
        name,version=line.split('==');key=name.lower().replace('_','-')
        if installed.get(key)!=version:raise ValueError('Dependency version drift: '+name)

def activate(cfg,rid):
    if not rid or Path(rid).name!=rid:raise ValueError('Invalid release ID')
    folder=cfg.root/'releases'/rid;manifest=json.loads((folder/'manifest.json').read_text())
    if manifest['protocol']!='lucky-protected-v1':raise ValueError('Unsupported protected release')
    source=folder/'code'
    for file,digest in manifest['source_sha256'].items():
        p=source/file
        if not p.resolve().is_relative_to(source) or hashlib.sha256(p.read_bytes()).hexdigest()!=digest:raise ValueError('Release artifact changed: '+file)
    value=json.loads((cfg.root/'instance.json').read_text());value.update(source=str(source),frontend=str(source/'frontend/dist'),python=manifest['python'],release_id=rid)
    write(cfg.root/'instance.json',value);return ReleaseConfig.read(cfg.root)

def unit_name(cfg):return 'lucky-private-'+cfg.instance_id[:8]+'.service'
def install_unit(cfg):
    name=unit_name(cfg);units=Path.home()/'.config/systemd/user';units.mkdir(parents=True,exist_ok=True)
    cmd=['bwrap','--ro-bind','/','/','--bind',str(cfg.root),str(cfg.root),'--proc','/proc','--dev','/dev','--chdir',str(cfg.source),str(cfg.python),'-B','-m','backend.release.manager','--root',str(cfg.root)]
    shell='exec '+shlex.join(cmd);content=f'''# Managed Lucky instance {cfg.instance_id}
[Unit]
Description=Lucky protected personal instance {cfg.instance_id[:8]}
After=network-online.target
[Service]
Type=simple
WorkingDirectory={cfg.source}
ExecStart=/bin/bash -lc {shlex.quote(shell)}
ExecStop={cfg.python} -B -m backend.release.signal_stop --root {cfg.root}
Restart=on-failure
RestartSec=10
TimeoutStopSec=300
KillMode=mixed
UMask=0077
NoNewPrivileges=true
[Install]
WantedBy=default.target
'''
    target=units/name
    if target.exists() and not target.read_text().startswith('# Managed Lucky instance '+cfg.instance_id):raise ValueError('Refuse replacing an unrelated unit')
    target.write_text(content);subprocess.run(['systemctl','--user','daemon-reload'],check=True);return name

def start(cfg):
    if not (cfg.frontend/'index.html').is_file():raise ValueError('Stage and activate a built release first')
    if (cfg.root/'restore-transaction.json').exists():raise ValueError('An interrupted restore must be completed before starting this instance')
    if (cfg.root/'maintenance').exists():
        from backend.release.operations import inspect_db
        for path in (cfg.db,cfg.checkpoint,cfg.access):
            if path.exists():inspect_db(path)
        (cfg.root/'maintenance').unlink()
    if not running(cfg):
        require_free_port(cfg.port)
    subprocess.run(['systemctl','--user','enable','--now',install_unit(cfg)],check=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    deadline=time.monotonic()+40
    while time.monotonic()<deadline:
        try:
            r=httpx.get(f'http://127.0.0.1:{cfg.port}/access/ready',timeout=1)
            if r.status_code==200 and r.json().get('protected') and r.json().get('instance_id')==cfg.instance_id:
                state=json.loads((cfg.root/'service.json').read_text())
                if all((cfg.root/(role+'-runtime.json')).exists() and json.loads((cfg.root/(role+'-runtime.json')).read_text()).get('pid')==state['children'].get(role) and time.time()-(cfg.root/(role+'.heartbeat')).stat().st_mtime<6 for role in ('api','worker')):return
        except (httpx.HTTPError,OSError,ValueError,KeyError):pass
        time.sleep(.3)
    raise RuntimeError('Private environment did not become ready; inspect its private service log')

def require_free_port(port):
    with socket.socket() as probe:
        # Match Uvicorn's restart semantics: an old TIME_WAIT connection does
        # not own a listening service. A live listener still rejects this bind.
        probe.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        try:probe.bind(('127.0.0.1',port))
        except OSError:raise ValueError('Dedicated port is already occupied; no existing service was changed') from None

def running(cfg):
    result=subprocess.run(['systemctl','--user','is-active',unit_name(cfg)],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True)
    return result.stdout.strip()=='active'

def stop(cfg):
    name=unit_name(cfg)
    # Only the unit derived from this instance ID, never global process matching.
    subprocess.run(['systemctl','--user','stop',name],check=False,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    deadline=time.monotonic()+5
    while (cfg.root/'service.json').exists() and time.monotonic()<deadline:time.sleep(.1)

def stopped_operation(cfg,action,restart=True):
    from backend.release.operations import exclusive
    was=running(cfg);(cfg.root/'maintenance').write_text('private maintenance\n')
    stop(cfg)
    ok=False
    try:
        with exclusive(cfg):value=action()
        ok=True;return value
    finally:
        if ok:
            (cfg.root/'maintenance').unlink(missing_ok=True)
            if restart and was:start(ReleaseConfig.read(cfg.root))


def schedule(cfg):
    units=Path.home()/'.config/systemd/user';stem='lucky-private-'+cfg.instance_id[:8]+'-maintenance'
    command=shlex.join([str(cfg.python),'-B','-m','backend.release.cli','--root',str(cfg.root),'maintenance'])
    service=f'''# Managed Lucky instance {cfg.instance_id}
[Unit]
Description=Encrypted backup and retention for Lucky {cfg.instance_id[:8]}
[Service]
Type=oneshot
WorkingDirectory={cfg.source}
ExecStart=/bin/bash -lc {shlex.quote(command)}
UMask=0077
TimeoutStartSec=420
'''
    timer=f'''# Managed Lucky instance {cfg.instance_id}
[Unit]
Description=Daily private Lucky backup
[Timer]
OnCalendar=*-*-* 03:30:00 Asia/Shanghai
Persistent=true
Unit={stem}.service
[Install]
WantedBy=timers.target
'''
    for name,content in ((stem+'.service',service),(stem+'.timer',timer)):
        target=units/name
        if target.exists() and not target.read_text().startswith('# Managed Lucky instance '+cfg.instance_id):raise ValueError('Refuse replacing an unrelated unit')
        target.write_text(content)
    subprocess.run(['systemctl','--user','daemon-reload'],check=True)
    subprocess.run(['systemctl','--user','enable','--now',stem+'.timer'],check=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    return stem+'.timer'
