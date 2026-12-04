"""Trips reconcile from daily records, never increment progress on save."""
import json
from uuid import uuid4
from zoneinfo import ZoneInfo
from backend.errors import AppError
from backend.services.travel_config import travel_config

class TravelService:
    def __init__(self,game):
        self.game,self.store,self.cfg=game,game.store,travel_config()

    def _health_rows(self,db,scope,start,today):
        if scope=='real':
            return db.execute("SELECT date,steps FROM daily_health WHERE user_id=1 AND source='manual' AND is_demo=0 AND date>=? AND date<=?",(start,today)).fetchall()
        return db.execute('SELECT date,steps FROM demo_health WHERE date>=? AND date<=?',(start,today)).fetchall()

    def _snapshot(self,route):
        cities={c.id:c.model_dump(mode='json') for c in self.cfg.cities}
        return dict(id=route.id,name=route.name,origin=cities[route.origin],stops=[cities[s] for s in route.stops],
            steps_per_waypoint=self.cfg.steps_per_waypoint,city_reward=self.cfg.city_reward,destination_reward=self.cfg.destination_reward)

    def _event(self,db,trip,kind,index,city,reward,steps):
        db.execute('INSERT INTO travel_events(scope,trip_id,kind,node_index,city_id,created_at,reward,eligible_steps) VALUES(?,?,?,?,?,?,?,?)',
            (trip['scope'],trip['id'],kind,index,city,self.game.stamp(),reward,steps))

    def reconcile(self,db,scope):
        row=db.execute("SELECT * FROM trips WHERE scope=? AND status='active'",(scope,)).fetchone()
        if not row:return
        trip=dict(row);route=json.loads(trip['route_snapshot'])
        today=str(self.game._now.astimezone(ZoneInfo(trip['timezone'])).date())
        total=0
        for r in self._health_rows(db,scope,trip['start_day'],today):
            if r['steps'] is None:continue
            if r['date']==trip['start_day']:
                if trip['start_steps'] is not None:total+=max(0,r['steps']-trip['start_steps'])
            else:total+=r['steps']
        count=trip['completed_nodes'];cost=route['steps_per_waypoint'];stops=route['stops']
        while count<len(stops) and total >= (count+1)*cost:
            city=stops[count]['id']
            first=db.execute('INSERT OR IGNORE INTO city_unlocks VALUES(?,?,?,?)',(scope,city,self.game.stamp(),route['city_reward'])).rowcount
            reward=route['city_reward'] if first else 0
            if first:self.game._award(db,scope,'city:'+city,'city',city,reward,dict(trip_id=trip['id'],eligible_steps=total))
            count+=1
            self._event(db,trip,'city',count,city,reward,total)
        complete=count==len(stops)
        db.execute('UPDATE trips SET eligible_steps=?,completed_nodes=?,status=?,completed_at=? WHERE id=?',
            (total,count,'completed' if complete else 'active',self.game.stamp() if complete else None,trip['id']))
        if complete:
            rewarded=self.game._award(db,scope,'travel:first_destination','travel','first_trip_destination',route['destination_reward'],dict(trip_id=trip['id']))
            self._event(db,trip,'completed',count,stops[-1]['id'],route['destination_reward'] if rewarded else 0,total)

    def _view(self,row):
        t=dict(row);route=json.loads(t['route_snapshot']);cost=route['steps_per_waypoint'];count=t['completed_nodes']
        complete=t['status']=='completed'
        return dict(id=t['id'],route=route,started_at=t['started_at'],start_day=t['start_day'],timezone=t['timezone'],start_steps=t['start_steps'],
            status=t['status'],eligible_steps=t['eligible_steps'],completed_nodes=count,completed_at=t['completed_at'],
            current_node=None if complete else route['stops'][count]['id'],
            node_progress=cost if complete else max(0,min(cost,t['eligible_steps']-count*cost)),
            total_target=cost*len(route['stops']))

    def _summary(self,db,scope):
        state=self.game._state(db,scope)
        current=db.execute("SELECT * FROM trips WHERE scope=? AND status='active'",(scope,)).fetchone()
        unlocks={r['city_id']:dict(r) for r in db.execute('SELECT * FROM city_unlocks WHERE scope=?',(scope,))}
        today=str(self.game.today());rows=self._health_rows(db,scope,today,today)
        return dict(scope=scope,is_demo=scope=='demo',unlocked=state['stage']=='adult',balance=state['balance'],today=today,
            today_steps=rows[0]['steps'] if rows else None,
            routes=[self._snapshot(r) for r in self.cfg.routes],current=self._view(current) if current else None,
            cities=[{**c.model_dump(mode='json'),'unlocked':c.id in unlocks,'unlocked_at':unlocks.get(c.id,{}).get('unlocked_at')} for c in self.cfg.cities],
            history=[self._view(r) for r in db.execute("SELECT * FROM trips WHERE scope=? AND status='completed' ORDER BY rowid DESC LIMIT 50",(scope,))],
            events=[dict(r) for r in db.execute('SELECT id,trip_id,kind,node_index,city_id,created_at,reward,eligible_steps FROM travel_events WHERE scope=? ORDER BY id DESC LIMIT 100',(scope,))],
            diary=dict(available=False,message='AI旅行日记暂未开放，旅行事件已保存。'))

    def summary(self,scope):
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE');self.game.reconcile(db,scope)
            return self._summary(db,scope)

    def start(self,scope,data):
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            previous=db.execute('SELECT * FROM trips WHERE scope=? AND request_id=?',(scope,str(data.request_id))).fetchone()
            if previous:
                if previous['route_id']!=data.route_id:raise AppError(409,'IDEMPOTENCY_CONFLICT','此请求编号已用于另一条路线。')
                self.game.reconcile(db,scope)
                return dict(trip_id=previous['id'],replayed=True,travel=self._summary(db,scope))
            self.game.reconcile(db,scope);self.game._require_pet(db,scope)
            if self.game._state(db,scope)['stage']!='adult':raise AppError(409,'TRAVEL_LOCKED','永久解锁成年阶段后，才能开始城市旅行。')
            if db.execute("SELECT 1 FROM trips WHERE scope=? AND status='active'",(scope,)).fetchone():raise AppError(409,'TRIP_ACTIVE','请完成当前旅行后，再选择下一条路线。')
            route=next((r for r in self.cfg.routes if r.id==data.route_id),None)
            if route is None:raise AppError(404,'ROUTE_NOT_FOUND','路线不存在。')
            today=str(self.game.today());rows=self._health_rows(db,scope,today,today)
            start_steps=rows[0]['steps'] if rows else None
            tid=str(uuid4());snapshot=self._snapshot(route)
            db.execute('''INSERT INTO trips(id,scope,request_id,route_id,route_snapshot,started_at,start_day,timezone,start_steps,status)
                VALUES(?,?,?,?,?,?,?,?,?,'active')''',(tid,scope,str(data.request_id),route.id,json.dumps(snapshot,ensure_ascii=False),self.game.stamp(),today,self.store.timezone,start_steps))
            self._event(db,dict(id=tid,scope=scope),'started',0,route.origin,0,0)
            return dict(trip_id=tid,replayed=False,travel=self._summary(db,scope))

    def demo_steps(self,data):
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            day=str(self.game.today())
            db.execute('''INSERT INTO demo_health(date,steps,active_kcal) VALUES(?,?,0)
                ON CONFLICT(date) DO UPDATE SET steps=excluded.steps''',(day,data.steps))
            self.game.reconcile(db,'demo','demo_steps_revision')
            self.game.event(db,'demo','demo_steps_revision',dict(date=day,steps=data.steps))
            return self._summary(db,'demo')
