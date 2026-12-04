"""Deterministic game settlement. All writes use one SQLite transaction."""
import json
from datetime import timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo
from backend.errors import AppError
from backend.services.game_config import game_config

STAGES = ('baby', 'youth', 'adult')
TASK_NAMES = {
    'daily_login': '每日见面', 'daily_steps_goal': '个人步数目标',
    'daily_active_kcal_goal': '个人活动目标', 'daily_pet_interaction': '陪伴互动',
}


def progression_for(xp, cfg):
    amount = Decimal(str(xp))
    adult = cfg.xp['stages']['adult']['min_total_xp']
    if amount < adult:
        width = cfg.xp['pre_adult_xp_per_level']
        level = int(amount // width) + cfg.xp['starting_level']
        floor = (level-cfg.xp['starting_level'])*width
        ceiling = floor+width
    else:
        level = cfg.xp['adult_xp_to_next_level']['starts_at_level']
        floor = adult
        while amount >= floor+cfg.next_cost(level):
            floor += cfg.next_cost(level)
            level += 1
        ceiling = floor+cfg.next_cost(level)
    stage = max((s for s in STAGES if amount >= cfg.xp['stages'][s]['min_total_xp']),key=STAGES.index)
    return dict(level=level, xp_stage=stage, level_start_xp=float(floor),
                next_level_xp=float(ceiling), xp_to_next_level=float(ceiling-amount),
                progress_in_level=float(amount-floor), level_cost=float(ceiling-floor))


class GameService:
    def __init__(self, store):
        self.store, self.cfg = store, game_config()
        self._now = store.now()

    def stamp(self):
        return self._now.isoformat()

    def today(self):
        return self._now.astimezone(ZoneInfo(self.store.timezone)).date()

    def event(self, db, scope, kind, details):
        db.execute('INSERT INTO game_events(scope,kind,created_at,details_json) VALUES(?,?,?,?)',
                   (scope,kind,self.stamp(),json.dumps(details,ensure_ascii=False)))

    def _state(self, db, scope):
        return dict(db.execute('SELECT * FROM game_state WHERE scope=?',(scope,)).fetchone())

    def _has_pet(self, db, scope):
        return scope == 'demo' or db.execute('SELECT 1 FROM pets WHERE user_id=1').fetchone() is not None

    def _require_pet(self, db, scope):
        if not self._has_pet(db,scope):
            raise AppError(409,'PET_REQUIRED','先创建一位伙伴，再开始任务和互动。')

    def _award(self, db, scope, key, kind, ref, amount, evidence):
        from backend.services.wallet import transfer
        return transfer(db,self,scope,key,kind,ref,amount,evidence)

    def _definitions(self):
        definitions=[]
        for metric, entries, unit in [('steps_total',self.cfg.steps_achievements,'步'),
                                       ('kcal_total',self.cfg.kcal_achievements,'活动 kcal')]:
            for threshold,reward in sorted(entries.items()):
                definitions.append(dict(id=f'{metric}:{threshold}',metric=metric,threshold=threshold,
                    reward=reward,name=f'累计 {threshold:,} {unit}',badge='footprint' if unit=='步' else 'flame'))
        for stage,reward in self.cfg.growth_rewards.items():
            definitions.append(dict(id=f'growth:{stage}',metric='total_xp',
                threshold=self.cfg.xp['stages'][stage]['min_total_xp'],reward=reward,
                name='初长成 · 少年' if stage=='youth' else '独当一面 · 成年',badge=stage))
        return definitions

    def reconcile(self, db, scope='real', reason='health_settlement'):
        today = str(self.today())
        if scope == 'real':
            rows = db.execute("SELECT steps,active_kcal FROM daily_health WHERE user_id=1 AND source='manual' AND is_demo=0 AND date<=?",(today,)).fetchall()
        else:
            rows = db.execute('SELECT steps,active_kcal FROM demo_health WHERE date<=?',(today,)).fetchall()
        kcal = sum((Decimal(str(r['active_kcal'])) for r in rows if r['active_kcal'] is not None),Decimal(0))
        xp = float(kcal*Decimal(str(self.cfg.xp['active_kcal_to_xp'])))
        steps = sum(r['steps'] or 0 for r in rows)
        old = self._state(db,scope)
        prog = progression_for(xp,self.cfg)
        stage = max(old['stage'],prog['xp_stage'],key=STAGES.index)
        appearance = old['appearance_stage'] if old['manual_appearance'] else stage
        db.execute('UPDATE game_state SET total_xp=?,steps_total=?,level=?,stage=?,appearance_stage=? WHERE scope=?',
                   (xp,steps,prog['level'],stage,appearance,scope))
        if scope == 'real':
            db.execute('UPDATE pets SET total_xp=?,level=?,stage=?,appearance_stage=? WHERE user_id=1',
                       (xp,prog['level'],stage,appearance))
        if old['total_xp'] != xp or old['steps_total'] != steps or old['stage'] != stage:
            self.event(db,scope,'growth_recalculated',dict(reason=reason,before_xp=old['total_xp'],
                after_xp=xp,before_steps=old['steps_total'],after_steps=steps,stage=stage))
        if not self._has_pet(db,scope):
            return
        values=dict(total_xp=xp,kcal_total=float(kcal),steps_total=steps)
        # Already unlocked achievements are immutable. Avoid repeatedly issuing
        # no-op writes for every historical milestone on each health revision.
        # The transaction and INSERT OR IGNORE still arbitrate new awards.
        unlocked={r[0] for r in db.execute('SELECT achievement_id FROM achievements WHERE scope=?',(scope,))}
        for d in self._definitions():
            if d['id'] in unlocked or values[d['metric']] < d['threshold']:
                continue
            added = db.execute('INSERT OR IGNORE INTO achievements VALUES(?,?,?,?)',
                               (scope,d['id'],self.stamp(),d['reward'])).rowcount
            if added:
                self._award(db,scope,'achievement:'+d['id'],'achievement',d['id'],d['reward'],
                            dict(metric=d['metric'],value=values[d['metric']],threshold=d['threshold'],config_version=self.cfg.version))
                self.event(db,scope,'achievement_unlocked',dict(id=d['id'],reward=d['reward']))

        from backend.services.travel import TravelService
        TravelService(self).reconcile(db,scope)

    def _goals(self, db, scope, day, read_only=False):
        if not read_only:
            db.execute('INSERT OR IGNORE INTO user_goals VALUES(?,?,?,?)',
                (scope,'0001-01-01',self.cfg.goals.daily_steps,self.cfg.goals.daily_active_kcal))
        row=db.execute('SELECT * FROM user_goals WHERE scope=? AND effective_date<=? ORDER BY effective_date DESC LIMIT 1',(scope,str(day))).fetchone()
        return dict(row) if row else dict(steps=self.cfg.goals.daily_steps, active_kcal=self.cfg.goals.daily_active_kcal)

    def _day(self, db, scope, read_only=False):
        today = str(self.today())
        goals = self._goals(db,scope,today,read_only)
        if not read_only:
            db.execute('''INSERT OR IGNORE INTO task_days(scope,day,timezone,steps_goal,kcal_goal)
                          VALUES(?,?,?,?,?)''',(scope,today,self.store.timezone,goals['steps'],goals['active_kcal']))
        row=db.execute('SELECT * FROM task_days WHERE scope=? AND day=?',(scope,today)).fetchone()
        return dict(row) if row else dict(scope=scope,day=today,timezone=self.store.timezone,
            steps_goal=goals['steps'],kcal_goal=goals['active_kcal'],logged_in=0,interacted=0,rest_day=0)

    def _tasks(self, db, scope, read_only=False):
        day = self._day(db,scope,read_only)
        if scope == 'real':
            row = db.execute("SELECT steps,active_kcal FROM daily_health WHERE user_id=1 AND date=? AND source='manual' AND is_demo=0",(day['day'],)).fetchone()
        else:
            row = db.execute('SELECT steps,active_kcal FROM demo_health WHERE date=?',(day['day'],)).fetchone()
        health = dict(row) if row else dict(steps=None,active_kcal=None)
        eligibility = {
            'daily_login': bool(day['logged_in']),
            'daily_steps_goal': not day['rest_day'] and health['steps'] is not None and health['steps'] >= day['steps_goal'],
            'daily_active_kcal_goal': not day['rest_day'] and health['active_kcal'] is not None and health['active_kcal'] >= day['kcal_goal'],
            'daily_pet_interaction': bool(day['interacted']),
        }
        claimed={r[0] for r in db.execute("SELECT reference_id FROM coin_ledger WHERE scope=? AND period=? AND event_type='task'",(scope,day['day']))}
        tasks=[]
        for key,name in TASK_NAMES.items():
            exercise = key in ('daily_steps_goal','daily_active_kcal_goal')
            tasks.append(dict(id=key,name=name,reward=self.cfg.rewards[key].amount,
                completed=bool(eligibility[key]),claimed=key in claimed,
                claimable=bool(eligibility[key]) and key not in claimed and self._has_pet(db,scope),
                paused=bool(exercise and day['rest_day']),
                target=day['steps_goal'] if key=='daily_steps_goal' else day['kcal_goal'] if key=='daily_active_kcal_goal' else None,
                current=health['steps'] if key=='daily_steps_goal' else health['active_kcal'] if key=='daily_active_kcal_goal' else None))
        return day, tasks, health

    def _summary(self, db, scope, read_only=False):
        state=self._state(db,scope)
        prog=progression_for(state['total_xp'],self.cfg)
        day,tasks,health=self._tasks(db,scope,read_only)
        today=self.today()
        next_goals=db.execute('SELECT effective_date,steps,active_kcal FROM user_goals WHERE scope=? AND effective_date>? ORDER BY effective_date LIMIT 1',(scope,str(today))).fetchone()
        earned=db.execute("SELECT COALESCE(SUM(amount),0) FROM coin_ledger WHERE scope=? AND period=? AND event_type='task'",(scope,str(today))).fetchone()[0]
        unlocked={r['achievement_id']:dict(r) for r in db.execute('SELECT * FROM achievements WHERE scope=?',(scope,))}
        kcal=float(Decimal(str(state['total_xp']))/Decimal(str(self.cfg.xp['active_kcal_to_xp'])))
        values=dict(total_xp=state['total_xp'],steps_total=state['steps_total'],kcal_total=kcal)
        achievements=[]
        for d in self._definitions():
            item=unlocked.get(d['id'])
            achievements.append({**d,'current':values[d['metric']], 'unlocked':bool(item),
                'unlocked_at':item['unlocked_at'] if item else None,'reward':item['reward'] if item else d['reward']})
        stage=state['stage']
        if stage == 'baby':
            next_unlock=f"累计 {self.cfg.xp['stages']['youth']['min_total_xp']:,} XP 解锁少年形象"
        elif stage == 'youth':
            next_unlock=f"累计 {self.cfg.xp['stages']['adult']['min_total_xp']:,} XP 解锁成年与城市旅行"
        else:
            names = {'new_interaction':'新互动', 'home_theme_2':'新家园主题', 'travel_album':'旅行相册',
                     'limited_decor':'限定装饰', 'advanced_home_skin':'进阶家园外观'}
            milestones = self.cfg.xp['adult_milestone_levels']
            upcoming = next((level for level in sorted(milestones) if level > prog['level']), None)
            next_unlock = (f"Lv.{upcoming} · {names[milestones[upcoming]]}预告（玩法待开放）" if upcoming
                           else '城市旅行已开放 · 下一段旅程等你出发')
        mood='安心休息' if day['rest_day'] else '开心被陪伴' if day['interacted'] else '期待陪伴'
        vitality='休息中' if day['rest_day'] else '元气满满' if day['interacted'] else '等待互动'
        pet=dict(id=0,name='演示 Lucky',species=state['demo_species']) if scope=='demo' else None
        if scope=='real':
            row=db.execute('SELECT id,name,species FROM pets WHERE user_id=1').fetchone()
            pet=dict(row) if row else None
            if not read_only:
                db.execute('UPDATE pets SET mood=? WHERE user_id=1',(mood,))
        if pet:
            pet.update({k:state[k] for k in ('total_xp','level','stage','appearance_stage')},mood=mood)
        ledger=[dict(r) for r in db.execute('''SELECT id,event_type,reference_id,period,amount*direction AS amount,balance_after,created_at
            FROM coin_ledger WHERE scope=? ORDER BY id DESC LIMIT 50''',(scope,))]
        return dict(scope=scope,is_demo=scope=='demo',date=str(today),timezone=self.store.timezone,pet=pet,
            progression={**prog,'total_xp':state['total_xp'],'stage':stage,'appearance_stage':state['appearance_stage'],
                'unlocked_stages':list(STAGES[:STAGES.index(stage)+1]),'unlocked_features':['intercity_travel'] if stage=='adult' else [],
                'next_unlock':next_unlock},balance=state['balance'],daily_earned=earned,daily_max=self.cfg.daily_max,
            steps_total=state['steps_total'],kcal_total=kcal,closeness=state['closeness'],mood=mood,vitality=vitality,
            rest_day=bool(day['rest_day']),tasks=tasks,achievements=achievements,ledger=ledger,
            goals=dict(steps=day['steps_goal'],active_kcal=day['kcal_goal'],pending=dict(next_goals) if next_goals else None))

    def summary(self, scope='real'):
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            self.reconcile(db,scope,'read_reconciliation')
            return self._summary(db,scope)

    def act(self, action, scope='real', data=None):
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            self.reconcile(db,scope)
            self._require_pet(db,scope)
            day=self._day(db,scope)
            if action == 'check_in':
                db.execute('UPDATE task_days SET logged_in=1 WHERE scope=? AND day=?',(scope,day['day']))
            elif action == 'interact':
                if not day['interacted']:
                    cfg=self.cfg.pet['closeness']
                    db.execute('UPDATE game_state SET closeness=MIN(?,closeness+?) WHERE scope=?',
                               (cfg['max'],cfg['first_daily_interaction_increase'],scope))
                    self.event(db,scope,'pet_interaction',dict(day=day['day']))
                db.execute('UPDATE task_days SET interacted=1 WHERE scope=? AND day=?',(scope,day['day']))
            elif action == 'appearance':
                state=self._state(db,scope)
                if STAGES.index(data.stage)>STAGES.index(state['stage']):
                    raise AppError(409,'APPEARANCE_LOCKED','这个形象尚未解锁。')
                db.execute('UPDATE game_state SET appearance_stage=?,manual_appearance=1 WHERE scope=?',(data.stage,scope))
                if scope=='real':
                    db.execute('UPDATE pets SET appearance_stage=? WHERE user_id=1',(data.stage,))
            elif action == 'rest':
                db.execute('UPDATE task_days SET rest_day=? WHERE scope=? AND day=?',(int(data.rest_day),scope,day['day']))
            elif action == 'goals':
                effective=str(self.today()+timedelta(days=1))
                db.execute('''INSERT INTO user_goals VALUES(?,?,?,?) ON CONFLICT(scope,effective_date)
                    DO UPDATE SET steps=excluded.steps,active_kcal=excluded.active_kcal''',
                    (scope,effective,data.steps,data.active_kcal))
                self.event(db,scope,'goals_scheduled',dict(effective_date=effective,steps=data.steps,active_kcal=data.active_kcal))
            elif action == 'claim':
                _,tasks,health=self._tasks(db,scope)
                task=next((t for t in tasks if t['id']==data),None)
                if task is None:
                    raise AppError(404,'TASK_NOT_FOUND','任务不存在。')
                if not task['claimed']:
                    if not task['claimable']:
                        raise AppError(409,'TASK_NOT_READY','任务尚未完成，或今天已设为休息日。')
                    earned=db.execute("SELECT COALESCE(SUM(amount),0) FROM coin_ledger WHERE scope=? AND period=? AND event_type='task'",(scope,day['day'])).fetchone()[0]
                    if earned+task['reward']>self.cfg.daily_max:
                        raise AppError(409,'DAILY_LIMIT','已达到今日常规奖励上限。')
                    self._award(db,scope,f"task:{day['day']}:{data}",'task',data,task['reward'],dict(day=day,health=health))
            return self._summary(db,scope)

    def reset_demo(self, data):
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            # Delete only the isolated playground's tables/rows, never real records or chats.
            for table in ('travel_events','trips','purchases','inventory','city_unlocks','coin_ledger','achievements','task_days','user_goals','game_events'):
                db.execute(f"DELETE FROM {table} WHERE scope='demo'")
            db.execute('DELETE FROM demo_health')
            db.execute("DELETE FROM game_state WHERE scope='demo'")
            db.execute("INSERT INTO game_state(scope,demo_species) VALUES('demo',?)",(data.species,))
            xp=self.cfg.xp['stages'][data.stage]['min_total_xp']
            if data.stage=='adult':
                xp+=self.cfg.next_cost(self.cfg.xp['adult_xp_to_next_level']['starts_at_level'])
            if xp:
                db.execute('INSERT INTO demo_health VALUES(?,?,?)',(str(self.today()),
                    self.cfg.goals.daily_steps,float(Decimal(str(xp))/Decimal(str(self.cfg.xp['active_kcal_to_xp'])))))
            self.reconcile(db,'demo','demo_reset')
            self._day(db,'demo')
            db.execute("UPDATE task_days SET logged_in=1 WHERE scope='demo' AND day=?",(str(self.today()),))
            from backend.services.shop_config import catalog
            from backend.services.wallet import transfer
            target = catalog().demo_coins if data.funds == 'standard' else 0
            delta = target-self._state(db,'demo')['balance']
            transfer(db,self,'demo','demo_funding','demo','playground',delta,{'target':target})
            self.event(db,'demo','demo_reset',dict(stage=data.stage,species=data.species))
            return self._summary(db,'demo')
