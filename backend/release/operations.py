"""Local encrypted snapshots, explicit restore, and conservative task retention."""
from pathlib import Path
from contextlib import contextmanager
import os,fcntl,sqlite3,json,hashlib,time,secrets,zipfile,io
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from backend.release.auth import AccessStore

MAGIC=b'LUCKY27B1';AAD=b'Lucky private instance backup v1'
FILES={'business.sqlite':'data/business.sqlite','checkpoints.sqlite':'data/business.checkpoints.sqlite','access.sqlite':'private/access.sqlite','clock.json':'data/clock.json'}
@contextmanager
def exclusive(cfg):
    with (cfg.root/'runtime.lock').open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise RuntimeError('Stop this instance before backup/restore/erasure') from None
        yield

def key(cfg):
    p=cfg.root/'private/backup.key'
    if p.is_symlink():raise ValueError('Backup key must be a private regular file')
    if not p.exists():
        fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'wb') as f:f.write(secrets.token_bytes(32));f.flush();os.fsync(f.fileno())
    if p.stat().st_mode&0o077:raise ValueError('Backup key permissions must be 0600')
    value=p.read_bytes()
    if len(value)!=32:raise ValueError('Invalid backup key')
    return value

def inspect_db(path):
    with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True) as db:
        if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('SQLite integrity failed')
        if db.execute('PRAGMA foreign_key_check').fetchall():raise ValueError('SQLite foreign key check failed')
        return dict(tables=db.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table'").fetchone()[0],user_version=db.execute('PRAGMA user_version').fetchone()[0])

def snapshot(cfg):
    import tempfile,shutil
    folder=Path(tempfile.mkdtemp(prefix='snapshot-',dir=cfg.root/'private'));manifest=dict(format='lucky27-backup-v1',instance_id=cfg.instance_id,created_at=time.time(),source=str(cfg.source),frontend=str(cfg.frontend),files={})
    try:
        for name,relative in FILES.items():
            source=cfg.root/relative
            if name=='clock.json':
                if cfg.synthetic and source.exists():
                    from datetime import datetime
                    datetime.fromisoformat(json.loads(source.read_text())['now'])
                    shutil.copy2(source,folder/name);manifest['files'][name]=dict(sha256=hashlib.sha256(source.read_bytes()).hexdigest(),kind='synthetic_clock')
                continue
            if not source.exists():continue
            if source.is_symlink():raise ValueError('Refuse symlink database')
            target=folder/name
            with sqlite3.connect(source.as_uri()+'?mode=ro',uri=True) as src,sqlite3.connect(target) as dst:src.backup(dst)
            target.chmod(0o600)
            info=inspect_db(target);manifest['files'][name]=dict(sha256=hashlib.sha256(target.read_bytes()).hexdigest(),**info)
        if 'business.sqlite' not in manifest['files']:raise ValueError('Start the instance before creating a backup')
        buffer=io.BytesIO()
        with zipfile.ZipFile(buffer,'w',compression=zipfile.ZIP_DEFLATED) as z:
            z.writestr('manifest.json',json.dumps(manifest));
            for name in manifest['files']:z.write(folder/name,name)
        if buffer.tell()>256*1024*1024:raise ValueError('Snapshot exceeds the supported 256MB compressed backup bound')
        nonce=secrets.token_bytes(12);encrypted=AESGCM(key(cfg)).encrypt(nonce,buffer.getvalue(),AAD)
        output=cfg.root/'backups'/('backup-'+str(time.time_ns())+'.luckybackup')
        fd=os.open(output,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
        with os.fdopen(fd,'wb') as f:f.write(MAGIC+nonce+encrypted);f.flush();os.fsync(f.fileno())
        return output,manifest
    finally:shutil.rmtree(folder)

def unpack(cfg,backup,destination):
    backup=Path(backup)
    if backup.stat().st_size>256*1024*1024+1024:raise ValueError('Oversized encrypted backup')
    payload=backup.read_bytes()
    if len(payload)>256*1024*1024+1024 or not payload.startswith(MAGIC):raise ValueError('Invalid or oversized encrypted backup')
    from cryptography.exceptions import InvalidTag
    try:plain=AESGCM(key(cfg)).decrypt(payload[len(MAGIC):len(MAGIC)+12],payload[len(MAGIC)+12:],AAD)
    except InvalidTag:raise ValueError('Backup authentication failed; no database changed') from None
    with zipfile.ZipFile(io.BytesIO(plain)) as z:
        names=set(z.namelist())
        if not names<=set(FILES)|{'manifest.json'} or 'manifest.json' not in names:raise ValueError('Unexpected archive entries')
        if sum(i.file_size for i in z.infolist())>512*1024*1024:raise ValueError('Uncompressed backup exceeds 512MB bound')
        manifest=json.loads(z.read('manifest.json'))
        if manifest['format']!='lucky27-backup-v1' or manifest['instance_id']!=cfg.instance_id:raise ValueError('Backup belongs to another instance')
        if names!={'manifest.json',*manifest['files']}:raise ValueError('Incomplete snapshot')
        for name,info in manifest['files'].items():
            value=z.read(name)
            if hashlib.sha256(value).hexdigest()!=info['sha256']:raise ValueError('Snapshot digest mismatch')
            p=destination/name;p.write_bytes(value);p.chmod(0o600)
            if name=='clock.json':
                if not cfg.synthetic:raise ValueError('A personal environment cannot restore a synthetic clock')
                from datetime import datetime
                datetime.fromisoformat(json.loads(p.read_text())['now'])
            else:inspect_db(p)
    return manifest

def restore(cfg,backup):
    import tempfile,shutil
    folder=Path(tempfile.mkdtemp(prefix='restore-',dir=cfg.root/'private'))
    try:
        manifest=unpack(cfg,backup,folder)
        # All validation precedes replacement. A local pre-restore encrypted
        # snapshot preserves rollback if an operator selected the wrong backup.
        marker=cfg.root/'restore-transaction.json'
        if marker.exists():safety=Path(json.loads(marker.read_text())['safety_backup'])
        else:
            safety,_=snapshot(cfg)
            marker.write_text(json.dumps(dict(target=str(backup),safety_backup=str(safety))))
            marker.chmod(0o600)
        for name,relative in FILES.items():
            target=cfg.root/relative
            for suffix in ('-wal','-shm','-journal'):
                sidecar=Path(str(target)+suffix)
                if sidecar.exists():sidecar.unlink()
            if name in manifest['files']:os.replace(folder/name,target)
            elif target.exists():target.unlink()
        access=AccessStore(cfg.access)
        with access.connect() as db:
            db.execute('DELETE FROM sessions');db.execute('UPDATE owner SET setup_hash=NULL,setup_expires=NULL');access.event(db,'backup_restored')
        # Stale pid permits cannot belong to a process after exclusive quiescence.
        with sqlite3.connect(cfg.db) as db:
            db.execute('DELETE FROM resource_permits')
            db.execute("UPDATE durable_tasks SET state='needs_review',error_code='RESTORE_REVIEW_REQUIRED',owner=NULL,lease_until=NULL,fence=fence+1 WHERE state IN ('queued','running')")
            db.execute("UPDATE planning_operations SET state='unknown',error_code='RESTORE_REVIEW_REQUIRED' WHERE state IN ('reserved','running','authorized')")
        marker.unlink()
        return dict(restored=True,source=manifest['source'],frontend=manifest['frontend'],safety_backup=safety.name,sessions_revoked=True,unfinished_tasks_require_review=True)
    finally:shutil.rmtree(folder)

def drill(cfg,backup):
    import tempfile,shutil
    folder=Path(tempfile.mkdtemp(prefix='drill-',dir=cfg.root/'private'))
    try:
        manifest=unpack(cfg,backup,folder)
        return dict(passed=True,files=manifest['files'],business_rows=counts(folder/'business.sqlite'),checkpoint_present='checkpoints.sqlite' in manifest['files'])
    finally:shutil.rmtree(folder)

def counts(path):
    with sqlite3.connect(path) as db:
        names=[r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        return {name:db.execute('SELECT COUNT(*) FROM "'+name+'"').fetchone()[0] for name in names}

def cleanup(cfg,days=30):
    if not 7<=days<=365:raise ValueError('Task retention must be 7–365 days')
    now=time.time();archived=0
    with sqlite3.connect(cfg.db,timeout=3) as db:
        db.execute('BEGIN IMMEDIATE')
        rows=db.execute("""SELECT id,kind,result FROM durable_tasks t WHERE state IN ('succeeded','cancelled')
          AND updated_at<? AND COALESCE(error_code,'')!='TASK_ARCHIVED'
          AND NOT EXISTS(SELECT 1 FROM task_provider_calls c WHERE c.task_id=t.id AND c.state!='completed')""",(now-days*86400,)).fetchall()
        for tid,kind,raw in rows:
            result=json.loads(raw) if raw else {};ref={k:result[k] for k in ('plan_id','next_plan_id','intake_id') if k in result}
            if kind in ('start_cycle','plan_generate') and result.get('id'):ref['plan_id']=result['id']
            stub=json.dumps(dict(archived=True,**ref))
            db.execute("UPDATE durable_tasks SET payload='{}',result=?,error_code='TASK_ARCHIVED' WHERE id=?",(stub,tid))
            db.execute("UPDATE task_provider_calls SET response=NULL,state='archived' WHERE task_id=?",(tid,))
            db.execute('UPDATE task_chat_receipts SET result=? WHERE task_id=?',(stub,tid))
            db.execute("INSERT INTO task_events(task_id,state,at) VALUES(?,'archived',?)",(tid,now));archived+=1
        db.execute('DELETE FROM admission_events WHERE at<?',(now-86400,))
        db.execute('DELETE FROM resource_permits WHERE expires_at<?',(now-3600,))
    AccessStore(cfg.access).cleanup()
    return dict(archived_tasks=archived,retention_days=days,idempotency_receipts_retained=True,pending_approvals_retained=True,business_and_checkpoint_untouched=True)

def erase(cfg,including_backups=False):
    # Only the new managed instance's fixed personal-data directories are erased.
    # Source checkouts and every historical acceptance directory are outside this scope.
    import shutil
    for sub in ('data','logs'):
        folder=cfg.root/sub
        for p in folder.iterdir():
            if p.is_dir():shutil.rmtree(p)
            else:p.unlink()
    if including_backups:
        for p in (cfg.root/'backups').glob('*.luckybackup'):p.unlink()
    access=AccessStore(cfg.access)
    with access.connect() as db:db.execute('DELETE FROM content_reviews');db.execute('DELETE FROM sessions');access.event(db,'personal_data_erased')
    return dict(erased=True,account_password_retained=True,backups_removed=including_backups,external_downloads_and_provider_copies_removed=False)


def prune_backups(cfg,keep=7):
    if not 2<=keep<=30:raise ValueError('Keep 2–30 encrypted snapshots')
    pinned=set()
    for file in ('rollback.json','restore-transaction.json'):
        p=cfg.root/file
        if p.exists():
            data=json.loads(p.read_text())
            for k in ('backup','safety_backup','target'):
                if data.get(k):pinned.add(Path(data[k]).name)
    candidates=sorted((cfg.root/'backups').glob('backup-*.luckybackup'),reverse=True);removed=[]
    for p in candidates[keep:]:
        if p.name not in pinned:p.unlink();removed.append(p.name)
    return dict(kept_latest=keep,pinned_rollback_backups=len(pinned),removed=removed)
