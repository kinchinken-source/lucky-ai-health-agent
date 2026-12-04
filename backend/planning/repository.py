import json
import hashlib
from datetime import timedelta
from zoneinfo import ZoneInfo
from uuid import uuid4
from backend.errors import AppError
from backend.planning.database import migrate


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


class Repository:
    def __init__(self, store):
        self.store = store

    def initialize(self, rolling=False, product=False):
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            migrate(db, self.stamp())
            if rolling:
                from backend.planning.database import migrate_rolling
                migrate_rolling(db, self.stamp())
                if product:
                    from backend.planning.database import migrate_product
                    migrate_product(db,self.stamp())

    def stamp(self):
        return self.store.now().isoformat()

    def profile(self):
        with self.store.connect() as db:
            row = db.execute('SELECT body FROM health_profiles WHERE user_id=1').fetchone()
        return json.loads(row[0]) if row else None

    def save_profile(self, data):
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT version FROM health_profiles WHERE user_id=1').fetchone()
            if data.version != (row[0] if row else 0):
                raise AppError(409, 'PROFILE_CONFLICT', '画像已改变，请刷新后重试。')
            body = data.model_dump(mode='json') | {'version': data.version + 1}
            db.execute('INSERT INTO health_profiles VALUES(1,?,?,?) ON CONFLICT(user_id) DO UPDATE SET version=excluded.version,body=excluded.body,updated_at=excluded.updated_at',
                       (body['version'], encode(body), self.stamp()))
        return body

    def goals(self, include_rolling=False):
        with self.store.connect() as db:
            rows = [dict(id=r['id'], **json.loads(r['body'])) for r in db.execute('SELECT * FROM goals ORDER BY created_at DESC')]
        return rows if include_rolling else [g for g in rows if g.get('contract_version') not in ('planning-v2.2','planning-v2.3')]

    def create_goal(self, data):
        gid = str(uuid4())
        with self.store.connect() as db:
            db.execute('INSERT INTO goals VALUES(?,1,?,1,?)', (gid, encode(data.model_dump(mode='json')), self.stamp()))
        return {'id': gid, **data.model_dump(mode='json')}

    def log(self, data):
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            current = db.execute('SELECT COALESCE(MAX(version),0) FROM habit_logs WHERE date=? AND kind=?',
                                 (str(data.date), data.kind)).fetchone()[0]
            if current != data.version:
                raise AppError(409, 'LOG_CONFLICT', '记录已更新，请刷新。')
            body = data.model_dump(mode='json') | {'version': current + 1}
            db.execute('INSERT INTO habit_logs(date,kind,version,body,created_at) VALUES(?,?,?,?,?)',
                       (str(data.date), data.kind, current + 1, encode(body), self.stamp()))
        return body

    def logs(self):
        with self.store.connect() as db:
            return [json.loads(r[0]) for r in db.execute('SELECT body FROM habit_logs ORDER BY id DESC LIMIT 200')]

    @staticmethod
    def digest(value):
        return hashlib.sha256(encode(value).encode()).hexdigest()

    def operation(self, db, kind, key, payload, plan_id=None, input_hash=None, call_limit=0):
        """Reserve or replay a command. Caller owns the business transaction."""
        if plan_id is not None and not db.execute('SELECT 1 FROM plans WHERE id=?', (plan_id,)).fetchone():
            raise AppError(404, 'PLAN_NOT_FOUND', '计划不存在。')
        fingerprint = self.digest(payload)
        old = db.execute('SELECT * FROM planning_operations WHERE user_id=1 AND kind=? AND request_key=?',
                         (kind, str(key))).fetchone()
        if old:
            if old['payload_hash'] != fingerprint or old['plan_id'] != plan_id:
                raise AppError(409, 'IDEMPOTENCY_CONFLICT', '此操作编号已经用于不同内容。')
            return dict(old), True
        oid = str(uuid4())
        stamp = self.stamp()
        db.execute('''INSERT INTO planning_operations(id,user_id,kind,request_key,plan_id,payload_hash,
            input_hash,state,call_limit,created_at,updated_at) VALUES(?,1,?,?,?,?,?,'reserved',?,?,?)''',
                   (oid, kind, str(key), plan_id, fingerprint, input_hash, call_limit, stamp, stamp))
        return dict(db.execute('SELECT * FROM planning_operations WHERE id=?', (oid,)).fetchone()), False

    def finish_operation(self, db, oid, refs, state='succeeded'):
        db.execute('UPDATE planning_operations SET state=?,result_refs=?,updated_at=? WHERE id=?',
                   (state, encode(refs), self.stamp(), oid))

    @staticmethod
    def rolling_enabled(db):
        return bool(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='rolling_cycles'").fetchone())

    def guard_legacy(self, db, pid=None, new_publication=False):
        if not self.rolling_enabled(db):
            return
        if pid and db.execute('SELECT 1 FROM rolling_cycles WHERE plan_id=?', (pid,)).fetchone():
            raise AppError(422, 'PLAN_CONTRACT_VERSION', '滚动计划请使用 rolling 接口。')
        if new_publication and (db.execute('SELECT 1 FROM rolling_cycles WHERE user_id=1').fetchone()
                or db.execute("SELECT 1 FROM planning_operations WHERE user_id=1 AND kind='legacy_bridge' AND state='succeeded'").fetchone()):
            raise AppError(409, 'PLANNING_MODE_CONFLICT', '已进入滚动计划，请使用滚动周期入口。')

    def legacy_inputs(self, db):
        """Keep day-grained legacy observations separate from rolling slot facts."""
        plans = []
        for row in db.execute('''SELECT p.id,p.published_version FROM plans p JOIN goals g ON g.id=p.goal_id
                WHERE g.user_id=1 AND NOT EXISTS(SELECT 1 FROM rolling_cycles c WHERE c.plan_id=p.id)
                AND (p.published_version IS NOT NULL OR EXISTS(
                    SELECT 1 FROM plan_approvals a WHERE a.plan_id=p.id AND a.action='approve')) ORDER BY p.id'''):
            version = row['published_version']
            if version is None:
                raise AppError(409, 'LEGACY_RECONCILIATION_REQUIRED', '历史发布版本不明确，请先核实原始审批记录。')
            body = db.execute('SELECT body FROM plan_versions WHERE plan_id=? AND version=?', (row['id'], version)).fetchone()
            if not body:
                raise AppError(409, 'LEGACY_RECONCILIATION_REQUIRED', '历史发布版本缺失，请先核实原始记录。')
            observations = [dict(r) for r in db.execute('SELECT * FROM execution_logs WHERE plan_id=? ORDER BY id', (row['id'],))]
            plans.append(dict(plan_id=row['id'], published_version=version, body_digest=self.digest(body[0]),
                              execution=observations))
        return plans

    def legacy_transition(self):
        with self.store.connect() as db:
            plans = self.legacy_inputs(db)
            old = db.execute("SELECT * FROM planning_operations WHERE user_id=1 AND kind='legacy_bridge' AND state='succeeded' ORDER BY rowid DESC LIMIT 1").fetchone()
            bridge = json.loads(old['result_refs']) if old else None
            stale = bool(old and old['input_hash'] != self.digest(plans))
        return dict(plans=[{k: p[k] for k in ('plan_id', 'published_version')} for p in plans],
                    bridge=bridge, stale=stale)

    def confirm_legacy(self, data):
        from datetime import date, datetime, time, timezone
        payload = data.model_dump(mode='json', exclude={'idempotency_key'})
        anchor = str(data.selected_plan_id)
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            op, old = self.operation(db, 'legacy_bridge', data.idempotency_key, payload, anchor)
            if old:return json.loads(op['result_refs'])
            facts = self.legacy_inputs(db)
            if {p['plan_id'] for p in facts} != {str(c.plan_id) for c in data.confirmations}:
                raise AppError(409, 'LEGACY_RECONCILIATION_REQUIRED', '请逐份确认全部已发布的历史计划，不能只确认最新一份。')
            first = db.execute('SELECT previous_plan_id FROM rolling_cycles ORDER BY created_at,plan_id LIMIT 1').fetchone()
            if first and first[0] != anchor:
                raise AppError(409, 'PLANNING_MODE_CONFLICT', '已建立的滚动链不能更换历史前驱。')
            previous = db.execute("SELECT audit_metadata FROM planning_operations WHERE kind='legacy_bridge' AND state='succeeded' ORDER BY rowid DESC LIMIT 1").fetchone()
            if previous and json.loads(previous[0]) != payload:
                raise AppError(409, 'LEGACY_RECONCILIATION_REQUIRED', '已确认的历史结束日期与前驱不可静默改写。')
            versions = {p['plan_id']: p['published_version'] for p in facts}
            for confirmation in data.confirmations:
                pid = str(confirmation.plan_id)
                if versions.get(pid) != confirmation.published_version:
                    raise AppError(409, 'PLAN_VERSION_CONFLICT', '历史发布版本已改变，请重新核对。')
                zone = ZoneInfo(confirmation.timezone)
                today = self.store.now().astimezone(zone).date()
                goal = db.execute('SELECT g.body FROM goals g JOIN plans p ON p.goal_id=g.id WHERE p.id=?', (pid,)).fetchone()
                start = json.loads(goal[0]).get('start_date')
                if confirmation.last_effective_date > today or (start and confirmation.last_effective_date < date.fromisoformat(start)):
                    raise AppError(422, 'LEGACY_END_INVALID', '结束日期必须可核实，不得在未来或早于原计划开始日期。')
            selected = next(c for c in data.confirmations if str(c.plan_id) == anchor)
            boundary = lambda c: datetime.combine(c.last_effective_date+timedelta(days=1), time.min, ZoneInfo(c.timezone)).astimezone(timezone.utc)
            if any(c.last_effective_date > selected.last_effective_date or boundary(c) > boundary(selected) for c in data.confirmations):
                raise AppError(409, 'LEGACY_RECONCILIATION_REQUIRED', '请选择最后实际使用的历史计划作为前驱，并核对各结束日期和时区。')
            digest = self.digest(facts)
            result = dict(previous_plan_id=anchor, confirmed_review_id=op['id'],
                          confirmations=payload['confirmations'], source_manifest_digest=digest)
            db.execute('UPDATE planning_operations SET input_hash=?,audit_metadata=? WHERE id=?', (digest, encode(payload), op['id']))
            self.finish_operation(db, op['id'], result)
        return result

    def legacy_review(self, db, pid):
        op = db.execute("SELECT * FROM planning_operations WHERE user_id=1 AND kind='legacy_bridge' AND plan_id=? AND state='succeeded' ORDER BY rowid DESC LIMIT 1", (pid,)).fetchone()
        if not op:
            raise AppError(409, 'LEGACY_RECONCILIATION_REQUIRED', '请先明确确认全部历史计划的结束情况。')
        facts = self.legacy_inputs(db)
        if op['input_hash'] != self.digest(facts):
            raise AppError(409, 'REVIEW_STALE', '历史执行数据已改变，请重新确认历史衔接。')
        result = json.loads(op['result_refs'])
        latest = {}
        for plan in facts:
            for row in plan['execution']:
                latest[(plan['plan_id'], row['day'])] = dict(plan_id=plan['plan_id'], day=row['day'],
                    version=row['version'], body=json.loads(row['body']), recorded_at=row['created_at'])
        summary = dict(source='legacy_day_observations', previous_plan_id=pid,
            previous_plan_version=next(p['published_version'] for p in facts if p['plan_id']==pid),
            confirmed_ends=result['confirmations'], legacy_day_observations=list(latest.values()),
            data_gaps=['legacy_day_observations_not_slot_comparable'],
            safety_review_flags=['unstructured_feedback_requires_review'] if any(x['body'].get('note') for x in latest.values()) else [],
            note='历史记录保留原按天粒度与状态；不转换为槽位完成率，不改写原 weeks 或执行记录。')
        return dict(review_id=op['id'], review_version=1, cutoff_at=op['created_at'],
                    source_manifest_digest=op['input_hash'], summary=summary)

    def create_rolling_goal(self, data):
        return self.create_goal(data)

    def rolling_goals(self):
        return [g for g in self.goals(include_rolling=True) if g.get('contract_version') in ('planning-v2.2','planning-v2.3')]

    def cycle_row(self, db, pid):
        row = db.execute('SELECT * FROM rolling_cycles WHERE plan_id=? AND user_id=1', (pid,)).fetchone()
        if not row:
            raise AppError(404, 'CYCLE_NOT_FOUND', '周期不存在。')
        return dict(row)

    def cycle(self, pid):
        from backend.planning.rolling import effective_phase
        with self.store.connect() as db:
            row = self.cycle_row(db, pid)
            plan = dict(db.execute('SELECT * FROM plans WHERE id=?', (pid,)).fetchone())
        return row | {'id': pid, 'cycle_id': pid, 'contract_version': 'planning-v2.2',
                      'effective_phase': effective_phase(row, self.store.now()),
                      'status': plan['status'], 'version': plan['version'],
                      'published_version': plan['published_version']}

    def cycles(self):
        with self.store.connect() as db:
            ids = [r[0] for r in db.execute('SELECT plan_id FROM rolling_cycles WHERE user_id=1 ORDER BY created_at,plan_id')]
        return [self.cycle(pid) for pid in ids]

    def create_cycle(self, data):
        from backend.planning.models import CycleWindow
        payload = data.model_dump(mode='json', exclude={'idempotency_key'})
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            prior = db.execute("SELECT * FROM planning_operations WHERE user_id=1 AND kind='create' AND request_key=?",
                               (str(data.idempotency_key),)).fetchone()
            if prior:
                if prior['payload_hash'] != self.digest(payload):
                    raise AppError(409, 'IDEMPOTENCY_CONFLICT', '创建编号已经用于不同周期输入。')
                return self.cycle(prior['plan_id'])
            goal = db.execute('SELECT body FROM goals WHERE id=? AND user_id=1', (str(data.goal_id),)).fetchone()
            if not goal or json.loads(goal['body']).get('contract_version') not in ('planning-v2.2','planning-v2.3'):
                raise AppError(422, 'PLAN_CONTRACT_VERSION', '请选择明确主要领域的滚动目标。')
            window = CycleWindow(start_date=data.start_date, end_date=data.start_date + timedelta(days=6), timezone=data.timezone)
            predecessor = str(data.previous_plan_id) if data.previous_plan_id else None
            existing = db.execute('SELECT plan_id FROM rolling_cycles WHERE user_id=1 AND previous_plan_id IS ?',
                                  (predecessor,)).fetchone()
            if existing:
                original = db.execute("SELECT input_hash FROM planning_operations WHERE kind='create' AND plan_id=? ORDER BY created_at LIMIT 1",
                                      (existing['plan_id'],)).fetchone()
                if original and original[0] == self.digest(payload):
                    op, _ = self.operation(db, 'create', data.idempotency_key, payload, existing['plan_id'], self.digest(payload))
                    self.finish_operation(db, op['id'], {'plan_id': existing['plan_id']})
                    return self.cycle(existing['plan_id'])
                raise AppError(409, 'CYCLE_EXISTS', '该周期已存在，请在原周期内创建新版本。')
            today = self.store.now().astimezone(ZoneInfo(data.timezone)).date()
            if data.start_date < today:
                raise AppError(422, 'CYCLE_START_EXPIRED', '周期不能从过去日期开始。')
            if predecessor:
                rolling_previous = db.execute('SELECT 1 FROM rolling_cycles WHERE plan_id=?', (predecessor,)).fetchone()
                if not rolling_previous:
                    from datetime import date
                    from backend.planning.rolling import window_bounds
                    review = self.legacy_review(db, predecessor)
                    if review['review_id'] != str(data.confirmed_review_id):
                        raise AppError(409, 'REVIEW_STALE', '请选择当前已确认的历史衔接记录。')
                    if db.execute('SELECT 1 FROM rolling_cycles WHERE user_id=1').fetchone():
                        raise AppError(409, 'PREDECESSOR_REQUIRED', '请接续滚动链的最近周期。')
                    for end in review['summary']['confirmed_ends']:
                        last = date.fromisoformat(end['last_effective_date'])
                        old_window = dict(start_date=str(last-timedelta(days=6)), end_date=str(last), timezone=end['timezone'])
                        if data.start_date <= last or window_bounds(window.model_dump(mode='json'))[0] < window_bounds(old_window)[1]:
                            raise AppError(409, 'CYCLE_OVERLAP', '新周期不得与任何已确认的历史有效日期重叠。')
                else:
                    self.check_predecessor(db, predecessor, data, window)
            elif db.execute('SELECT 1 FROM rolling_cycles WHERE user_id=1').fetchone():
                raise AppError(409, 'PREDECESSOR_REQUIRED', '请关联最近已关闭的周期。')
            elif self.legacy_inputs(db):
                raise AppError(409, 'LEGACY_RECONCILIATION_REQUIRED', '请先确认历史计划的结束情况，不能自动推断。')
            if db.execute("SELECT 1 FROM rolling_cycles WHERE user_id=1 AND phase!='closed'").fetchone():
                raise AppError(409, 'CYCLE_BUSY', '请先结束当前周期。')
            pid, request_id = str(uuid4()), str(uuid4())
            stamp = self.stamp()
            domain = json.loads(goal['body'])['primary_domain']
            db.execute('''INSERT INTO plans(id,goal_id,request_key,status,version,snapshot,epoch,parent_id,created_at)
                VALUES(?,?,?,'running',0,'pending',0,?,?)''', (pid, str(data.goal_id), request_id, predecessor, stamp))
            from backend.planning.rich import template
            db.execute('''INSERT INTO rolling_cycles(plan_id,user_id,previous_plan_id,primary_domain,start_date,
                end_date,timezone,template_id,phase,created_at,updated_at)
                VALUES(?,1,?,?,?,?,?,?,'planning',?,?)''',
                       (pid, predecessor, domain, str(window.start_date), str(window.end_date), window.timezone,
                        template(json.loads(goal['body'])), stamp, stamp))
            if json.loads(goal['body']).get('contract_version')=='planning-v2.3' and predecessor and db.execute("SELECT 1 FROM pragma_table_info('rolling_cycles') WHERE name='product_layout'").fetchone():
                prior=db.execute('SELECT final_review_id FROM rolling_cycles WHERE plan_id=?',(predecessor,)).fetchone()
                report=db.execute('SELECT body FROM weekly_reviews WHERE id=?',(prior[0],)).fetchone() if prior and prior[0] else None
                report=json.loads(report[0]) if report else {}
                proposals=(report.get('narrative') or {}).get('proposed_adjustments',[])
                minutes=next((p['proposed_daily_minutes'] for p in proposals if p.get('proposed_daily_minutes') is not None and p['change']=='reduce_workload'),None)
                if minutes is not None:
                    profile=json.loads(db.execute('SELECT body FROM health_profiles WHERE user_id=1').fetchone()[0])
                    if len(minutes)!=7 or any(type(n)is not int or n<0 or n>profile['available_minutes'][i] for i,n in enumerate(minutes)):
                        raise AppError(409,'REVIEW_STALE','候选调整超出最新确认时间预算，请重新复盘。')
                    db.execute('UPDATE rolling_cycles SET product_layout=? WHERE plan_id=?',(encode(dict(proposed_daily_minutes=minutes,based_on_review=report['review_id'],origin='review_candidate',requires_approval=True)),pid))
            op, _ = self.operation(db, 'create', data.idempotency_key, payload, pid, self.digest(payload))
            self.finish_operation(db, op['id'], {'plan_id': pid})
        return self.cycle(pid)

    def check_predecessor(self, db, predecessor, data, window):
        from backend.planning.rolling import window_bounds
        previous = self.cycle_row(db, predecessor)
        if previous['phase'] != 'closed' or previous['final_review_id'] != str(data.confirmed_review_id):
            raise AppError(409, 'PREVIOUS_CYCLE_OPEN', '请先确认并关闭上一周期。')
        from backend.planning.snapshot import review_inputs
        review = db.execute('SELECT body FROM weekly_reviews WHERE id=? AND plan_id=?',
                            (str(data.confirmed_review_id), predecessor)).fetchone()
        if not review or json.loads(review[0]).get('source_manifest_digest') != review_inputs(self, db, predecessor)[1]:
            raise AppError(409, 'REVIEW_STALE', '上一周期复盘已失效，请先重新确认。')
        from datetime import date
        if data.start_date <= date.fromisoformat(previous['end_date']):
            raise AppError(409, 'CYCLE_OVERLAP', '下一周期不得与上一周期重叠。')
        from backend.planning.rolling import window_bounds
        if window_bounds(window.model_dump(mode='json'))[0] < window_bounds(previous)[1]:
            raise AppError(409, 'CYCLE_OVERLAP', '时区变化后周期仍不能重叠。')
        if db.execute('SELECT 1 FROM rolling_cycles WHERE previous_plan_id=?', (predecessor,)).fetchone():
            raise AppError(409, 'CYCLE_EXISTS', '上一周期已有后继。')
