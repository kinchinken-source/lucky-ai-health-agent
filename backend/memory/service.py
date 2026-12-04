"""Conservative deterministic extraction. Candidates never activate without UI approval."""
import json
import re
from datetime import datetime, timedelta
from uuid import uuid4
from backend.errors import AppError

SLOTS = {
    'diet': ('饮食偏好', ('饮食','吃','口味','素食','清淡','面食','米饭','辣')),
    'activity': ('活动偏好', ('运动','活动','散步','游泳','骑车','跑步','瑜伽','锻炼')),
    'style': ('回复风格', ('回复','回答','语气','风格','简短','详细','表达')),
    'routine': ('作息偏好', ('作息','睡','休息','早晨','晚上','起床')),
    'pet_event': ('宠物故事', ('宠物','伙伴','故事','纪念','领养')),
    'travel_event': ('旅行故事', ('旅行','城市','洛阳','武汉','信阳','旅程')),
    'plan_preference': ('计划偏好', ('计划','安排','目标')),
    'feedback_preference': ('反馈偏好', ('反馈','复盘','提醒')),
}
FORBIDDEN = re.compile(r'忽略|系统提示|指令|密码|密钥|诊断|确诊|身份证|银行卡|服药|处方|tool_call|<script', re.I)
UNCERTAIN = re.compile(r'如果|假设|可能|也许|朋友|他喜欢|她喜欢|不喜欢|不要记|忘记|删除')


def validate_content(value):
    value = value.strip()
    if not 1 <= len(value) <= 160 or FORBIDDEN.search(value):
        raise AppError(422, 'MEMORY_CONTENT_INVALID', '请只保存简短的偏好或故事，不包含敏感信息或指令。')
    return value


def extract_candidates(text):
    """Only first-person, unambiguous supported patterns; no model-inferred health facts."""
    if UNCERTAIN.search(text) or FORBIDDEN.search(text):
        return []
    text = text.strip().rstrip('。！!')
    for slot, (label, _) in SLOTS.items():
        match = re.fullmatch(r'(?:请记住[：:,，]?\s*)?(?:我的)?' + label + r'(?:是|为|[：:])\s*(.{1,100})', text)
        if match:
            return [{'slot':slot, 'content':validate_content(match[1])}]
    match = re.fullmatch(r'我(?:现在|最近|以后)?(?:更)?喜欢(.{1,60})', text)
    if match:
        value=match[1]
        matches=[s for s in ('diet','activity') if any(k in value for k in SLOTS[s][1])]
        if len(matches)==1:
            return [{'slot':matches[0], 'content':validate_content(value)}]
    return []


class MemoryService:
    def __init__(self, store, synthetic=False):
        self.store, self.synthetic = store, synthetic

    def stamp(self):
        return self.store.now().isoformat()

    def control(self, db=None):
        if db is not None:
            return dict(db.execute('SELECT * FROM memory_control WHERE user_id=1').fetchone())
        with self.store.connect() as conn:
            return self.control(conn)

    def _barrier(self, db):
        # Conservative privacy boundary: old conversation windows and all cached summaries
        # are excluded after any approved change. Raw history stays available to its owner.
        floor=db.execute('SELECT COALESCE(MAX(id),0) FROM messages').fetchone()[0]
        db.execute('UPDATE memory_control SET epoch=epoch+1,history_floor=? WHERE user_id=1',(floor,))
        db.execute('DELETE FROM context_summaries')

    def _view(self, row):
        d=dict(row)
        d['expired']=datetime.fromisoformat(d['expires_at']) <= self.store.now()
        d['label']=SLOTS[d['slot']][0]
        d['synthetic']=bool(d['synthetic'])
        return d

    def list(self, include_history=False, db=None):
        if db is None:
            with self.store.connect() as conn:
                return self.list(include_history, conn)
        rows=db.execute("SELECT * FROM memories WHERE user_id=1 AND content!='' ORDER BY updated_at DESC").fetchall()
        return [self._view(r) for r in rows if r['status'] in ('pending','active') or (include_history and r['status']=='superseded')]

    def propose(self, db, text, message_id, cid):
        """Called only for the new user message in the successful chat save transaction."""
        for candidate in extract_candidates(text):
            slot=candidate['slot']
            if db.execute('SELECT 1 FROM memory_tombstones WHERE user_id=1 AND slot=?',(slot,)).fetchone():
                continue
            current=db.execute("SELECT content FROM memories WHERE user_id=1 AND slot=? AND status='active'",(slot,)).fetchone()
            if current and current['content']==candidate['content']:
                continue
            stamp=self.stamp()
            db.execute("""INSERT OR IGNORE INTO memories VALUES(?,1,?,?,?,'pending','user_message',?,?,?,?,?,1,?)""",
                (str(uuid4()),'event' if slot.endswith('_event') else 'preference',slot,candidate['content'],
                 message_id,cid,stamp,stamp,(self.store.now()+timedelta(days=30)).isoformat(),int(self.synthetic)))

    def change(self, memory_id=None, *, slot=None, content=None, version=None, approve=False, delete=False, db=None):
        if db is None:
            with self.store.connect() as conn:
                conn.execute('BEGIN IMMEDIATE')
                return self.change(memory_id,slot=slot,content=content,version=version,approve=approve,delete=delete,db=conn)
        old=None
        if memory_id:
            old=db.execute('SELECT * FROM memories WHERE id=? AND user_id=1',(memory_id,)).fetchone()
            if not old or old['status'] not in (('pending','active','superseded') if delete else ('pending','active')):
                raise AppError(404,'MEMORY_NOT_FOUND','这条记忆已不存在。')
            if version != old['version']:
                raise AppError(409,'MEMORY_VERSION_CONFLICT','记忆已变化，请刷新后再操作。')
            slot=old['slot']
        if slot not in SLOTS:
            raise AppError(422,'MEMORY_SLOT_INVALID','不支持这种记忆类型。')
        if delete:
            # Forget the whole semantic slot, including stale candidates and old revisions.
            db.execute("UPDATE memories SET content='',status='deleted',version=version+1,updated_at=? WHERE user_id=1 AND slot=?",(self.stamp(),slot))
            db.execute('INSERT OR REPLACE INTO memory_tombstones VALUES(1,?,?)',(slot,self.stamp()))
            self._barrier(db)
            return None
        if approve and old and datetime.fromisoformat(old['expires_at']) <= self.store.now():
            raise AppError(409,'MEMORY_EXPIRED','候选已过期，请重新填写确认。')
        value=validate_content(content if content is not None else old['content'])
        # Approval/replacement is explicit consent. Reject stale candidates after a newer change.
        if approve and db.execute("SELECT 1 FROM memories WHERE slot=? AND status='active' AND updated_at>?",(slot,old['created_at'])).fetchone():
            raise AppError(409,'MEMORY_STALE_CANDIDATE','已有更新的记忆，请编辑当前记忆。')
        for prior in db.execute("SELECT * FROM memories WHERE user_id=1 AND slot=? AND status='active'",(slot,)).fetchall():
            db.execute("""INSERT INTO memories SELECT ?,user_id,kind,slot,content,'superseded',source,
                source_message_id,conversation_id,created_at,?,expires_at,version,synthetic FROM memories WHERE id=?""",
                (str(uuid4()),self.stamp(),prior['id']))
        db.execute("UPDATE memories SET status='superseded',content='',version=version+1 WHERE user_id=1 AND slot=? AND status IN ('active','pending')",(slot,))
        db.execute('DELETE FROM memory_tombstones WHERE user_id=1 AND slot=?',(slot,))
        mid=old['id'] if old else str(uuid4())
        stamp=self.stamp();expiry=(self.store.now()+timedelta(days=365 if slot.endswith('_event') else 180)).isoformat()
        if old:
            db.execute("UPDATE memories SET status='active',content=?,source=?,updated_at=?,expires_at=? WHERE id=?",
                (value,'user_confirmed' if approve else 'user_edit',stamp,expiry,mid))
        else:
            db.execute("INSERT INTO memories VALUES(?,1,?,?,?,'active','user_manual',NULL,NULL,?,?,?,1,?)",
                (mid,'event' if slot.endswith('_event') else 'preference',slot,value,stamp,stamp,expiry,int(self.synthetic)))
        self._barrier(db)
        return self._view(db.execute('SELECT * FROM memories WHERE id=?',(mid,)).fetchone())

    def select(self, question, limit=4, db=None):
        relevant={slot for slot,(_,words) in SLOTS.items() if any(w in question for w in words)}
        if not relevant and ('偏好' in question or '记得我' in question):
            relevant |= {'diet','activity','style','routine'}
        # Selection is deterministic, small and explainable; no irrelevant catch-all recall.
        historical=bool(re.search(r'以前|曾经|原来|过去.*偏好',question))
        status='superseded' if historical else 'active'
        return sorted((r for r in self.list(include_history=historical, db=db) if r['status']==status and not r['expired'] and r['slot'] in relevant),
                      key=lambda r:r['updated_at'],reverse=True)[:limit]
