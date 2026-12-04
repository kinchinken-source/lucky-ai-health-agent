"""Whitelisted read-only business tools. No game settlement is called here."""
from contextlib import contextmanager
import sqlite3
from pydantic import BaseModel, ConfigDict
from backend.services.game import GameService
from backend.services.shop import ShopService
from backend.services.travel import TravelService

class NoArguments(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)

DESCRIPTIONS = {
    'get_today_health': '查询今日 SQLite 步数、活动 kcal、睡眠。缺失为未知，标明演示来源。无参数。',
    'get_health_trend': '查询最近 7 个本地日期健康记录及仅真实记录的已观测均值、样本天数，不把缺失当零。无参数。',
    'get_pet_status': '查询当前宠物名字、类型、等级、XP、永久阶段、外观、心情与亲密度。无参数。',
    'get_inventory': '查询真实金币余额、背包物品名称和数量。不能购买或使用。无参数。',
    'get_travel_status': '查询真实旅行资格、当前路线、下一站、剩余游戏步数。不是地理距离，不能开始或结算旅行。无参数。',
    'get_daily_tasks': '查询今日任务目标、完成和领取情况及休息日。不能领取或改变目标。无参数。',
}
TOOLS = [dict(type='function', function=dict(name=n, description=d, parameters=NoArguments.model_json_schema()))
         for n,d in DESCRIPTIONS.items()]

@contextmanager
def readonly(store):
    cache=getattr(store,'read_cache',None)
    if cache is not None and cache.path==store.path.resolve():
        with cache.connect() as db:
            db.execute('BEGIN')
            try:yield db
            finally:db.rollback()
        return
    db=sqlite3.connect(store.path.resolve().as_uri()+'?mode=ro',uri=True,timeout=1)
    db.row_factory=sqlite3.Row
    db.execute('PRAGMA query_only=ON')
    db.execute('BEGIN')
    try: yield db
    finally: db.close()

class BusinessTools:
    def __init__(self,store): self.store=store

    def execute(self,name):
        # Existing health and pet accessors contain SELECT only; reused unchanged.
        if name=='get_today_health':
            return {'timezone':self.store.timezone,**self.store.day(self.store.today())}
        if name=='get_health_trend':
            data=self.store.summary()
            metrics={}
            for field in ('steps','active_kcal','sleep_hours'):
                values=[d[field] for d in data['days'] if not d['is_demo'] and d[field] is not None]
                metrics[field]={'observed_days':len(values),'mean':round(sum(values)/len(values),2) if values else None}
            return {**data,'metrics':metrics,'averages_exclude_demo':True,'missing_is_zero':False}
        pet=self.store.pet() if name=='get_pet_status' else None
        game=GameService(self.store)
        with readonly(self.store) as db:
            if name=='get_inventory':
                data=ShopService(self.store)._summary(db,'real')
                names={p['item_id']:p['name'] for p in data['products']}
                return dict(scope='real',is_demo=False,balance=data['balance'],inventory=[
                    {**i,'name':names.get(i['item_id'],i['item_id'])} for i in data['inventory']])
            if name=='get_travel_status':
                data=TravelService(game)._summary(db,'real')
                trip=data['current']
                return dict(scope='real',is_demo=False,unlocked=data['unlocked'],current=trip,
                    next_city=trip['route']['stops'][trip['completed_nodes']]['name'] if trip else None,
                    remaining_game_steps=trip['route']['steps_per_waypoint']-trip['node_progress'] if trip else None,
                    unit='游戏步数，不是实际地理距离',settlement='读取已持久化状态；聊天不触发结算')
            data=game._summary(db,'real',read_only=True)
            if name=='get_daily_tasks':
                return {k:data[k] for k in ('date','timezone','scope','is_demo','rest_day','tasks','goals')}
            if name=='get_pet_status':
                return dict(scope='real',is_demo=False,pet=data['pet'] if pet else None,
                    progression=data['progression'],mood=data['mood'],vitality=data['vitality'],closeness=data['closeness'])
            raise ValueError('Unknown tool')
