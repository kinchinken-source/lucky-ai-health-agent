"""One owner per isolated instance. No public registration or tenant parameter."""
import hashlib,hmac,json,secrets,sqlite3,time,os
from contextlib import contextmanager
from pathlib import Path

class AccessError(Exception):
    def __init__(self,code,message,status=403):self.code,self.message,self.status=code,message,status

def digest(value):return hashlib.sha256(value.encode()).hexdigest()
def password_hash(password,salt):
    return hashlib.scrypt(password.encode(),salt=bytes.fromhex(salt),n=32768,r=8,p=1,maxmem=64*1024*1024).hex()
def valid_password(value):
    if not isinstance(value,str) or not 12<=len(value)<=256:raise AccessError('PASSWORD_LENGTH','密码需为12–256个字符。',422)

class AccessStore:
    idle_seconds=12*3600
    absolute_seconds=7*86400
    def __init__(self,path):
        self.path=Path(path);self.path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
        with self.connect() as db:
            db.executescript('''
            CREATE TABLE IF NOT EXISTS owner(id INTEGER PRIMARY KEY CHECK(id=1),salt TEXT,hash TEXT,setup_hash TEXT,setup_expires REAL,failures INTEGER NOT NULL DEFAULT 0,locked_until REAL NOT NULL DEFAULT 0);
            INSERT OR IGNORE INTO owner(id) VALUES(1);
            CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY,created REAL NOT NULL,seen REAL NOT NULL,expires REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS access_events(id INTEGER PRIMARY KEY,kind TEXT NOT NULL,at REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS content_reviews(sample_id TEXT NOT NULL,revision INTEGER NOT NULL,decision TEXT NOT NULL,population TEXT NOT NULL,note TEXT NOT NULL,at REAL NOT NULL,PRIMARY KEY(sample_id,revision));
            ''')
        self.path.chmod(0o600)
    @contextmanager
    def connect(self):
        db=sqlite3.connect(self.path,timeout=3);db.row_factory=sqlite3.Row
        try:yield db;db.commit()
        except BaseException:db.rollback();raise
        finally:db.close()
    def configured(self):
        with self.connect() as db:return bool(db.execute('SELECT hash FROM owner WHERE id=1').fetchone()[0])
    def event(self,db,kind):db.execute('INSERT INTO access_events(kind,at) VALUES(?,?)',(kind,time.time()))
    def setup_link(self,origin):
        token=secrets.token_urlsafe(32)
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            if db.execute('SELECT hash FROM owner WHERE id=1').fetchone()[0]:raise AccessError('ALREADY_CONFIGURED','账户已设置，请正常登录。',409)
            db.execute('UPDATE owner SET setup_hash=?,setup_expires=? WHERE id=1',(digest(token),time.time()+1800))
            self.event(db,'setup_link_issued')
        return origin+'/access/setup#'+token
    def issue_session(self,db):
        token=secrets.token_urlsafe(32);now=time.time()
        db.execute('INSERT INTO sessions VALUES(?,?,?,?)',(digest(token),now,now,now+self.absolute_seconds))
        return token
    def setup(self,token,password):
        if not isinstance(token,str) or not 32<=len(token)<=128:raise AccessError('SETUP_LINK_INVALID','设置链接无效或过期。')
        valid_password(password)
        with self.connect() as db:
            r=db.execute('SELECT * FROM owner WHERE id=1').fetchone()
            if r['hash'] or not r['setup_hash'] or r['setup_expires']<time.time() or not hmac.compare_digest(r['setup_hash'],digest(token)):
                raise AccessError('SETUP_LINK_INVALID','设置链接无效或过期；请在服务器重新生成专属链接。')
        salt=secrets.token_hex(16);hashed=password_hash(password,salt)
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE');r=db.execute('SELECT * FROM owner WHERE id=1').fetchone()
            if r['hash'] or not r['setup_hash'] or r['setup_expires']<time.time() or not hmac.compare_digest(r['setup_hash'],digest(token)):
                raise AccessError('SETUP_LINK_INVALID','设置链接无效或过期；请在服务器重新生成专属链接。')
            db.execute('UPDATE owner SET salt=?,hash=?,setup_hash=NULL,setup_expires=NULL WHERE id=1',(salt,hashed))
            self.event(db,'owner_configured');return self.issue_session(db)
    def login(self,password):
        if not isinstance(password,str) or len(password)>256:raise AccessError('LOGIN_FAILED','密码不正确。',401)
        now=time.time()
        # A single owner account and global bounded lockout avoid IP/proxy spoofing.
        with self.connect() as db:
            r=db.execute('SELECT * FROM owner WHERE id=1').fetchone()
            if r['locked_until']>now:raise AccessError('LOGIN_RATE_LIMIT','登录尝试过多，请五分钟后重试。',429)
        actual=password_hash(password,r['salt'] or '0'*32)
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE');current=db.execute('SELECT * FROM owner WHERE id=1').fetchone()
            if current['locked_until']>time.time():raise AccessError('LOGIN_RATE_LIMIT','登录尝试过多，请五分钟后重试。',429)
            if not current['hash'] or current['hash']!=r['hash'] or not hmac.compare_digest(actual,current['hash']):
                failures=current['failures']+1;db.execute('UPDATE owner SET failures=?,locked_until=? WHERE id=1',(failures,time.time()+300 if failures>=5 else 0));self.event(db,'login_rejected')
                error=AccessError('LOGIN_FAILED','密码不正确。',401)
            else:
                db.execute('UPDATE owner SET failures=0,locked_until=0 WHERE id=1');self.event(db,'login_succeeded');return self.issue_session(db)
        raise error
    def session(self,token):
        if not token or len(token)>128:return None
        now=time.time()
        with self.connect() as db:
            row=db.execute('SELECT * FROM sessions WHERE token_hash=?',(digest(token),)).fetchone()
            if not row or row['expires']<=now or now-row['seen']>self.idle_seconds:return None
            if now-row['seen']>60:db.execute('UPDATE sessions SET seen=? WHERE token_hash=?',(now,digest(token)))
            return dict(owner='owner',expires_at=row['expires'],identity_scope='one_owner_one_database')
    def logout(self,token):
        with self.connect() as db:db.execute('DELETE FROM sessions WHERE token_hash=?',(digest(token or ''),));self.event(db,'logout')
    def change_password(self,old,new):
        valid_password(new)
        with self.connect() as db:r=db.execute('SELECT * FROM owner WHERE id=1').fetchone()
        if not isinstance(old,str) or len(old)>256 or not hmac.compare_digest(password_hash(old,r['salt']),r['hash']):raise AccessError('LOGIN_FAILED','原密码不正确。',401)
        salt=secrets.token_hex(16);hashed=password_hash(new,salt)
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            if db.execute('SELECT hash FROM owner WHERE id=1').fetchone()[0]!=r['hash']:raise AccessError('ACCOUNT_CHANGED','账户状态已变化，请重新登录。',409)
            db.execute('UPDATE owner SET salt=?,hash=? WHERE id=1',(salt,hashed));db.execute('DELETE FROM sessions');self.event(db,'password_changed');return self.issue_session(db)
    def cleanup(self):
        with self.connect() as db:
            db.execute('DELETE FROM sessions WHERE expires<? OR seen<?',(time.time(),time.time()-self.idle_seconds))
            db.execute('DELETE FROM access_events WHERE at<?',(time.time()-90*86400,))
