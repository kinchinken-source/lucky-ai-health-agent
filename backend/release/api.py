from datetime import date,datetime,timedelta,timezone
from typing import Literal
from fastapi import Body
from pydantic import Field
from backend.models.schemas import Schema
from backend.release.auth import AccessError
from backend.release.reviews import ReviewSamples
from backend.release.config import VERSION
import json,os,time

class DeleteHealth(Schema):
    date:date
    confirm_source_only:Literal[True]

def mount(app,access,cfg):
    app.version=VERSION;samples=ReviewSamples(access)
    @app.get('/api/release/status')
    def status():
        queue={}
        with app.state.store.connect() as db:
            queue={r[0]:r[1] for r in db.execute('SELECT state,COUNT(*) FROM durable_tasks GROUP BY state')}
        def age(path):return round(time.time()-path.stat().st_mtime) if path.exists() else None
        return dict(version=VERSION,protected=True,instance_id=cfg.instance_id,identity_scope='one_owner_one_database',
            synthetic=cfg.synthetic,provider='synthetic_fixture' if cfg.fake else 'SlotDeepSeekPlanner / DeepSeekProvider',
            model_configured=bool(app.state.settings.api_key) and not cfg.fake,queue=queue,
            api_heartbeat_age_seconds=age(cfg.root/'api.heartbeat'),worker_heartbeat_age_seconds=age(cfg.root/'worker.heartbeat'),
            encrypted_backups=len(list((cfg.root/'backups').glob('*.luckybackup'))),
            privacy='当前源记录删除不抹除历史副本；完整擦除需停机执行。',professional_review='pending')
    @app.get('/api/release/review-samples')
    def sample_list():return samples.list()
    @app.post('/api/release/review-samples/{sample_id}')
    def sample_save(sample_id:str,data:dict=Body(...)):return samples.save(sample_id,data)
    @app.post('/api/release/export')
    def export():
        tables={};size=0
        with app.state.store.connect() as db:
            db.execute('BEGIN')
            names=[r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
            for name in names:
                if name in ('resource_permits','provider_circuit','admission_events'):continue
                rows=[]
                for row in db.execute('SELECT * FROM "'+name.replace('"','""')+'"'):
                    item=dict(row);size+=len(json.dumps(item,ensure_ascii=False).encode())
                    if size>50*1024*1024:raise AccessError('EXPORT_TOO_LARGE','导出超过50MB，请改用服务器加密备份。',413)
                    rows.append(item)
                tables[name]=rows
        with access.connect() as private:checks=[dict(r) for r in private.execute('SELECT * FROM content_reviews ORDER BY sample_id,revision')]
        return dict(personal_source_checks=checks,format='lucky-owner-export-v1',scope='本人业务数据，不含API密钥、登录凭据或会话Cookie；含私人的历史快照和模型上下文，请勿公开分享。',tables=tables)
    @app.post('/api/release/delete-health')
    def delete_health(data:DeleteHealth):
        from backend.services.game import GameService
        with app.state.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            active=db.execute("SELECT 1 FROM durable_tasks WHERE state IN ('queued','running') LIMIT 1").fetchone()
            direct=db.execute("SELECT 1 FROM resource_permits WHERE kind='agent' AND state='active' AND expires_at>? LIMIT 1",(time.time(),)).fetchone()
            if active or direct:raise AccessError('PRIVACY_BUSY','请先取消正在进行的任务并等待结束，再删除源记录。',409)
            changed=db.execute('DELETE FROM daily_health WHERE user_id=1 AND date=?',(str(data.date),)).rowcount
            if not changed:return dict(deleted=False,historical_copies_removed=False)
            game=GameService(app.state.store);game.event(db,'real','health_source_deleted',{'date':str(data.date)})
            game.reconcile(db,'real','health_source_deleted')
            # A removed source must not remain in a reusable dialogue summary.
            db.execute('DELETE FROM context_summaries')
        return dict(deleted=True,deleted_source_date=str(data.date),historical_copies_removed=False,
            note='当前源记录已删除，后续统计显示缺失，待审批快照会失效；历史计划、对话、审计和备份仍可能保留副本。')
    @app.post('/api/release/advance-day')
    def advance():
        if not cfg.synthetic:raise AccessError('PERSONAL_CLOCK_FIXED','本人环境使用真实日期，不能推进合成时钟。',409)
        value=app.state.store.now()+timedelta(days=1)
        if value.date()>date(2027,1,31):raise AccessError('DEMO_CLOCK_LIMIT','合成演示日期已达上限，请创建新的合成环境。',409)
        target=cfg.root/'data/clock.json';temp=target.with_suffix('.tmp');temp.write_text(json.dumps({'now':value.isoformat()}));temp.chmod(0o600);temp.replace(target)
        return dict(today=str(app.state.store.today()),synthetic=True)
