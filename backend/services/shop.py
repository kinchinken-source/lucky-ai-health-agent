from uuid import uuid4
from backend.errors import AppError
from backend.services.game import GameService
from backend.services.shop_config import catalog
from backend.services.wallet import transfer

class ShopService:
    def __init__(self, store):
        self.store,self.game,self.catalog=store,GameService(store),catalog()

    def _summary(self,db,scope):
        inventory={r['item_id']:dict(r) for r in db.execute('SELECT * FROM inventory WHERE scope=?',(scope,))}
        cities={r[0] for r in db.execute('SELECT city_id FROM city_unlocks WHERE scope=?',(scope,))}
        products=[]
        for p in self.catalog.products:
            owned=inventory.get(p.id,{}).get('quantity',0)
            unlocked=p.city_id is None or p.city_id in cities
            products.append(dict(item_id=p.id,name=p.name,category=p.type,price=p.price,description=p.description,
                icon=p.icon,repeatable=p.repeatable,city_id=p.city_id,unlocked=unlocked,owned=owned,
                purchasable=unlocked and (p.repeatable or owned==0) and self.game._has_pet(db,scope)))
        return dict(scope=scope,is_demo=scope=='demo',balance=self.game._state(db,scope)['balance'],products=products,
            inventory=[dict(item_id=k,quantity=v['quantity'],acquired_at=v['acquired_at']) for k,v in inventory.items()],
            purchases=[dict(r) for r in db.execute('SELECT id,request_id,item_id,item_name,price,created_at FROM purchases WHERE scope=? ORDER BY rowid DESC LIMIT 50',(scope,))])

    def summary(self,scope):
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE');self.game.reconcile(db,scope)
            return self._summary(db,scope)

    def purchase(self,scope,data):
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            previous=db.execute('SELECT * FROM purchases WHERE scope=? AND request_id=?',(scope,str(data.request_id))).fetchone()
            if previous:
                if previous['item_id']!=data.item_id:raise AppError(409,'IDEMPOTENCY_CONFLICT','此请求编号已用于另一件商品，请重新确认购买。')
                return dict(purchase_id=previous['id'],replayed=True,shop=self._summary(db,scope))
            self.game.reconcile(db,scope);self.game._require_pet(db,scope)
            p=next((p for p in self.catalog.products if p.id==data.item_id),None)
            if not p:raise AppError(404,'ITEM_NOT_FOUND','商品不存在。')
            if p.city_id and not db.execute('SELECT 1 FROM city_unlocks WHERE scope=? AND city_id=?',(scope,p.city_id)).fetchone():
                raise AppError(409,'CITY_LOCKED','先抵达对应城市，才能购买这份纪念品。')
            owned=db.execute('SELECT 1 FROM inventory WHERE scope=? AND item_id=?',(scope,p.id)).fetchone()
            if owned and not p.repeatable:raise AppError(409,'ALREADY_OWNED','这件收藏已经在背包里了。')
            key='purchase:'+str(data.request_id)
            transfer(db,self.game,scope,key,'purchase',p.id,-p.price,dict(item_id=p.id,price=p.price,quantity=1))
            ledger=db.execute('SELECT id FROM coin_ledger WHERE scope=? AND event_key=?',(scope,key)).fetchone()[0]
            purchase_id=str(uuid4())
            db.execute('INSERT INTO purchases VALUES(?,?,?,?,?,?,?,?)',(purchase_id,scope,str(data.request_id),p.id,p.name,p.price,ledger,self.game.stamp()))
            db.execute('''INSERT INTO inventory VALUES(?,?,1,?) ON CONFLICT(scope,item_id)
                DO UPDATE SET quantity=inventory.quantity+1''',(scope,p.id,self.game.stamp()))
            return dict(purchase_id=purchase_id,replayed=False,shop=self._summary(db,scope))
