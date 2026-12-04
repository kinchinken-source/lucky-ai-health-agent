"""Versioned personal source checks, never a medical or plan approval."""
from pathlib import Path
import json,hashlib,time
from backend.config import ROOT
from backend.release.auth import AccessError

class ReviewSamples:
    def __init__(self,access,path=None):
        self.access=access;self.bank=json.loads(Path(path or ROOT/'knowledge/v27/review_samples.json').read_text())
        self.samples={s['id']:s for s in self.bank['samples']}
        with access.connect() as db:
            if 'sample_digest' not in {r[1] for r in db.execute('PRAGMA table_info(content_reviews)')}:
                db.execute("ALTER TABLE content_reviews ADD COLUMN sample_digest TEXT NOT NULL DEFAULT ''")
    def digest(self,sample):return hashlib.sha256(json.dumps(sample,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    def list(self):
        result=[]
        with self.access.connect() as db:
            for sample in self.samples.values():
                row=db.execute('SELECT * FROM content_reviews WHERE sample_id=? ORDER BY revision DESC LIMIT 1',(sample['id'],)).fetchone()
                result.append(sample|dict(owner_review=dict(row) if row and row['sample_digest']==self.digest(sample) else None,last_revision=row['revision'] if row else 0,review_outdated=bool(row and row['sample_digest']!=self.digest(sample)),professional_review='pending'))
        return dict(version=self.bank['version'],samples=result,meaning='仅对证据支持范围做个人阅读核对，不等于健康计划批准或专业医学适宜性审核。')
    def save(self,sid,data):
        sample=self.samples.get(sid)
        if not sample:raise AccessError('SAMPLE_NOT_FOUND','审核样本不存在。',404)
        if set(data)!={'decision','population','note','expected_revision'} or data['decision'] not in ('pending','supported_scope','unclear','not_supported') or data['population'] not in ('pending','matches_scope','unknown','mismatch') or type(data['expected_revision']) is not int or data['expected_revision']<0 or not isinstance(data['note'],str) or not 3<=len(data['note'].strip())<=2000:
            raise AccessError('REVIEW_INPUT_INVALID','请填写核对结论、人群范围和具体依据。',422)
        digest=self.digest(sample)
        with self.access.connect() as db:
            db.execute('BEGIN IMMEDIATE');old=db.execute('SELECT * FROM content_reviews WHERE sample_id=? ORDER BY revision DESC LIMIT 1',(sid,)).fetchone();revision=old['revision'] if old else 0
            same=old and old['sample_digest']==digest and all(old[k]==data[k] for k in ('decision','population','note'))
            if same and revision==data['expected_revision']+1:return dict(old)
            if revision!=data['expected_revision']:raise AccessError('REVIEW_CONFLICT','核对记录已更新，请刷新再保存。',409)
            db.execute('INSERT INTO content_reviews(sample_id,revision,decision,population,note,at,sample_digest) VALUES(?,?,?,?,?,?,?)',(sid,revision+1,data['decision'],data['population'],data['note'],time.time(),digest))
            self.access.event(db,'source_check_saved')
            return dict(sample_id=sid,revision=revision+1,professional_review='pending',plan_approval_performed=False)
