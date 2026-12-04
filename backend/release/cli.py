"""Run through scripts/lucky-release; no credentials printed by any command."""
from pathlib import Path
import argparse,json,os,subprocess,sys,time
from backend.release.config import ReleaseConfig
from backend.release import controller as c,operations as op
from backend.release.auth import AccessStore
DEFAULT=Path.home()/'.local/share/lucky/v27-personal'

def main():
    os.umask(0o077)
    p=argparse.ArgumentParser(description='Manage only one isolated, authenticated Lucky instance')
    p.add_argument('--root',type=Path,default=DEFAULT)
    sub=p.add_subparsers(dest='command',required=True)
    create=sub.add_parser('init');create.add_argument('--port',type=int,default=18227);create.add_argument('--rag-index',type=Path,required=True);create.add_argument('--synthetic',action='store_true');create.add_argument('--fake',action='store_true')
    stage=sub.add_parser('build');stage.add_argument('--ref',default='HEAD');stage.add_argument('--label')
    deploy=sub.add_parser('deploy');deploy.add_argument('--release',required=True)
    for name in ('start','stop','status','check','setup-link','backup','cleanup','maintenance','schedule'):sub.add_parser(name)
    restore=sub.add_parser('restore');restore.add_argument('--backup',type=Path,required=True);restore.add_argument('--confirm-instance',required=True)
    rollback=sub.add_parser('rollback');rollback.add_argument('--confirm-instance',required=True)
    drill=sub.add_parser('drill');drill.add_argument('--backup',type=Path)
    erase=sub.add_parser('erase');erase.add_argument('--confirm-instance',required=True);erase.add_argument('--including-backups',action='store_true')
    reset=sub.add_parser('reset-login');reset.add_argument('--confirm-instance',required=True)
    a=p.parse_args()
    if a.command=='init':
        cfg=c.init(a.root,a.port,a.rag_index,a.synthetic,a.fake);print(json.dumps(dict(created=True,instance_id=cfg.instance_id,root=str(cfg.root),setup_link_file=str(cfg.root/'private/setup-link.txt'))));return
    cfg=ReleaseConfig.read(a.root)
    if hasattr(a,'confirm_instance') and a.confirm_instance!=cfg.instance_id:raise ValueError('Instance confirmation does not match; no data changed')
    with c.control(cfg.root):
        cmd=a.command
        if cmd=='build':print(json.dumps(dict(release_id=c.stage(cfg,a.ref,a.label))));return
        if cmd=='setup-link':print('Private setup link file:',c.setup_link(cfg));return
        if cmd=='start':c.start(cfg);print('Protected URL: http://127.0.0.1:'+str(cfg.port));return
        if cmd=='stop':c.stop(cfg);print('Only this instance stopped');return
        if cmd in ('status','check'):
            result=dict(version='2.7.0',root=str(cfg.root),instance_id=cfg.instance_id,active=c.running(cfg),bound_to='127.0.0.1',port=cfg.port,owner_configured=AccessStore(cfg.access).configured(),source=str(cfg.source),synthetic=cfg.synthetic)
            if cmd=='check':
                c.verify_dependencies(cfg.python,cfg.source)
                result['dependency_versions']='matched';result['private_permissions']=not bool(cfg.root.stat().st_mode&0o077)
                result['no_product_database']=cfg.db==cfg.root/'data/business.sqlite'
                result['model_configured']=json.loads((cfg.root/'api-runtime.json').read_text()).get('model_configured') if (cfg.root/'api-runtime.json').exists() else None
            print(json.dumps(result,indent=2));return
        if cmd=='cleanup':print(json.dumps(dict(tasks=op.cleanup(cfg),backups=op.prune_backups(cfg))));return
        if cmd=='schedule':print('Daily 03:30 Asia/Shanghai backup timer:',c.schedule(cfg));return
        if cmd=='maintenance':
            snapshot=c.stopped_operation(cfg,lambda:op.snapshot(cfg));verified=op.drill(cfg,snapshot[0])
            if not verified['passed']:raise ValueError('Backup rehearsal failed; retention not run')
            result=dict(backup=snapshot[0].name,drill_passed=True,tasks=op.cleanup(cfg),backups=op.prune_backups(cfg))
            c.write(cfg.root/'last-maintenance.json',result);print(json.dumps(result));return
        if cmd=='drill':
            backups=sorted((cfg.root/'backups').glob('*.luckybackup'));backup=a.backup or (backups[-1] if backups else None)
            if not backup:raise ValueError('Create an encrypted backup first')
            print(json.dumps(op.drill(cfg,backup)));return
        if cmd=='backup':
            result=c.stopped_operation(cfg,lambda:op.snapshot(cfg));print(json.dumps(dict(backup=str(result[0]),encrypted=True,consistent_quiesced=True)));return
        if cmd=='erase':
            value=c.stopped_operation(cfg,lambda:op.erase(cfg,a.including_backups),restart=False);print(json.dumps(value));return
        if cmd=='reset-login':
            def reset():
                access=AccessStore(cfg.access)
                with access.connect() as db:db.execute('UPDATE owner SET salt=NULL,hash=NULL,failures=0,locked_until=0');db.execute('DELETE FROM sessions');access.event(db,'local_login_reset')
                return c.setup_link(cfg)
            path=c.stopped_operation(cfg,reset);print('Private setup link file:',path);return
        if cmd=='restore':
            result=c.stopped_operation(cfg,lambda:op.restore(cfg,a.backup))
            if not AccessStore(cfg.access).configured():c.setup_link(cfg)
            print(json.dumps(result));return
        if cmd=='rollback':
            saved=json.loads((cfg.root/'rollback.json').read_text())
            def rollback():
                value=op.restore(cfg,Path(saved['backup']));c.activate(cfg,saved['release_id']);return value
            result=c.stopped_operation(cfg,rollback);print(json.dumps(result));return
        if cmd=='deploy':
            old=json.loads((cfg.root/'instance.json').read_text());was=c.running(cfg);backup=None;c.stop(cfg)
            try:
                with op.exclusive(cfg):
                    if cfg.db.exists():
                        backup,_=op.snapshot(cfg)
                        if old.get('release_id'):c.write(cfg.root/'rollback.json',dict(release_id=old['release_id'],backup=str(backup)))
                    current=c.activate(cfg,a.release)
                c.start(current)
            except Exception:
                c.stop(ReleaseConfig.read(cfg.root));c.write(cfg.root/'instance.json',old)
                if backup is not None:
                    with op.exclusive(cfg):op.restore(cfg,backup)
                if old.get('release_id') and was:c.start(ReleaseConfig.read(cfg.root))
                raise
            print(json.dumps(dict(deployed=a.release,protected_url='http://127.0.0.1:'+str(cfg.port),rollback_available=(cfg.root/'rollback.json').exists())));return

if __name__=='__main__':
    try:main()
    except (ValueError,RuntimeError,FileNotFoundError,subprocess.CalledProcessError) as exc:
        # Never print environments, model credentials or request bodies.
        print('Release operation failed:',str(exc)[:500],file=sys.stderr);raise SystemExit(1)
