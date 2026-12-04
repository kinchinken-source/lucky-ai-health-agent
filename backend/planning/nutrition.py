"""Audited meal records and source-backed calculations; no inferred intake."""
from datetime import date
import json
from uuid import UUID, uuid5, NAMESPACE_URL
from typing import Literal
from pydantic import Field, model_validator
from backend.models.schemas import Schema
from backend.config import ROOT
from backend.errors import AppError
from backend.planning.repository import encode

NUTRIENTS=('energy_kcal','protein_g','fat_g','carbohydrate_g','fiber_g','sodium_mg','calcium_mg','iron_mg')
UNITS={n:('kcal' if n=='energy_kcal' else 'mg' if n.endswith('_mg') else 'g') for n in NUTRIENTS}


def meal_window(db,start,end):
    """Compact, versioned actual observations for snapshots and weekly review."""
    rows=[];watermark=0
    for row in db.execute('''SELECT id,body FROM meal_events e WHERE user_id=1
        AND revision=(SELECT MAX(revision) FROM meal_events x WHERE x.record_id=e.record_id) ORDER BY id'''):
        body=json.loads(row['body'])
        if not str(start)<=body['date']<=str(end):continue
        watermark=max(watermark,row['id'])
        if body['deleted']:continue
        entry={k:body.get(k) for k in ('record_id','revision','date','meal','food_name','portion_text','grams','food_group','nutrition','nutrition_details')}
        entry['components']=[{k:p.get(k) for k in ('food_name','food_id','grams','food_group','portion_text','nutrition','weight_status')} for p in body.get('components',[])]
        rows.append(entry)
    return dict(start_date=str(start),end_date=str(end),watermark=watermark,records=rows[-100:],
        records_total=len(rows),records_truncated=len(rows)>100,
        data_scope='实际记录；未知份量和营养保持null，未记录不等于未进食。')


class MealComponent(Schema):
    food_name: str = Field(min_length=1,max_length=120)
    food_id: str | None = Field(default=None,max_length=60)
    grams: float | None = Field(default=None,gt=0,le=5000,allow_inf_nan=False)
    portion_text: str = Field(default='',max_length=100)
    food_group: Literal['vegetables','fruit','grains','legumes','protein','dairy','fats','mixed','unknown'] = 'unknown'


class MealInput(Schema):
    idempotency_key: UUID
    record_id: UUID | None = None
    expected_revision: int = Field(default=0,ge=0,strict=True)
    date: date
    meal: Literal['breakfast','lunch','dinner','snack']
    food_name: str = Field(min_length=1,max_length=120)
    food_id: str | None = Field(default=None,max_length=60)
    portion_text: str = Field(default='',max_length=100)
    grams: float | None = Field(default=None,gt=0,le=5000,allow_inf_nan=False)
    food_group: Literal['vegetables','fruit','grains','legumes','protein','dairy','fats','mixed','unknown'] = 'unknown'
    ingredients: str = Field(default='',max_length=2000)
    declared_allergens: list[str] = Field(default_factory=list,max_length=20)
    label_complete: bool = False
    deleted: bool = False
    components: list[MealComponent] = Field(default_factory=list,max_length=20)

    @model_validator(mode='after')
    def one_composition(self):
        if self.components and (self.food_id is not None or self.grams is not None):
            raise ValueError('组合餐食请在每个组成项中填写食品和克数，避免重复计算。')
        return self


class LabelInput(Schema):
    ingredients: str = Field(default='',max_length=2000)
    declared_allergens: list[str] = Field(default_factory=list,max_length=20)
    label_complete: bool = False


class NutritionService:
    def __init__(self,planning):self.planning,self.repo,self.store=planning,planning.repo,planning.store

    def initialize(self):
        with self.store.connect() as db:
            foods=json.loads((ROOT/'knowledge/v23/foods.json').read_text())
            extra=ROOT/'knowledge/v26/foods.json'
            if extra.exists():foods+=json.loads(extra.read_text())
            for food in foods:
                db.execute('INSERT OR IGNORE INTO food_references VALUES(?,?,?)',(food['id'],encode(food),self.repo.stamp()))

    def foods(self,query=''):
        with self.store.connect() as db:
            rows=[json.loads(r[0]) for r in db.execute('SELECT body FROM food_references ORDER BY id')]
        query=query.strip().lower()
        return [r for r in rows if not query or query in (r['name']+' '+r['description']+' '+r['id']).lower()][:100]

    def label_check(self,data,db=None):
        if db is None:profile=self.repo.profile() or {}
        else:
            row=db.execute('SELECT body FROM health_profiles WHERE user_id=1').fetchone()
            profile=json.loads(row[0]) if row else {}
        c=profile.get('structured_constraints',{})
        allergens=set(c.get('allergen_ids',[]));declared=set(data.declared_allergens)
        names={'peanut':'花生','milk':'牛奶','egg':'鸡蛋','wheat':'小麦','seafood':'海鲜','tree_nut':'坚果','soy':'大豆','sesame':'芝麻'}
        candidates=[a for a in allergens if names.get(a,a) in data.ingredients or a in data.ingredients.lower()]
        matched=sorted(allergens&declared)
        status='declared_match' if matched else 'possible_match' if candidates else 'no_listed_match' if data.label_complete and c.get('confirmed') and c.get('allergy_status')=='known' else 'unknown'
        return dict(status=status,declared_matches=matched,text_candidates=candidates,
            scope='只核对已确认限制与提供的标签；文本匹配不处理否定或交叉接触，不宣称无过敏风险。')

    def record(self,data):
        payload=data.model_dump(mode='json',exclude={'idempotency_key'})
        # Preserve pre-V2.6 idempotency fingerprints for the single-food API.
        if not data.components:payload.pop('components',None)
        fingerprint=self.repo.digest(payload)
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            old=db.execute('SELECT * FROM meal_events WHERE request_key=?',(str(data.idempotency_key),)).fetchone()
            if old:
                if old['payload_hash']!=fingerprint:raise AppError(409,'IDEMPOTENCY_CONFLICT','餐食编号已用于不同输入。')
                return json.loads(old['body'])
            if data.date>self.store.today():raise AppError(422,'FUTURE_DATE','不能预先记录未来实际餐食。')
            rid=str(data.record_id or uuid5(NAMESPACE_URL,'meal/'+str(data.idempotency_key)))
            prior=db.execute('SELECT revision FROM meal_events WHERE record_id=? ORDER BY revision DESC LIMIT 1',(rid,)).fetchone()
            revision=prior[0] if prior else 0
            if revision!=data.expected_revision:raise AppError(409,'LOG_CONFLICT','餐食记录已更新，请刷新。')
            parts=data.components or [MealComponent(food_name=data.food_name,food_id=data.food_id,
                grams=data.grams,portion_text=data.portion_text,food_group=data.food_group)]
            ids={p.food_id for p in parts if p.food_id}
            refs={r[0]:json.loads(r[1]) for r in db.execute('SELECT id,body FROM food_references WHERE id IN ('+','.join('?' for _ in ids)+')',tuple(ids))} if ids else {}
            if ids-set(refs):raise AppError(422,'FOOD_NOT_FOUND','该食品没有已核验的数据，改用未知食物记录或先选择来源。')
            components=[]
            for p in parts:
                ref=refs.get(p.food_id)
                values={n:(round(ref['nutrients_per_100g'][n]*p.grams/100,4) if ref and p.grams is not None and ref['nutrients_per_100g'].get(n) is not None else None) for n in NUTRIENTS}
                components.append(p.model_dump(mode='json')|dict(nutrition=values,food_source=ref,
                    food_group=p.food_group if p.food_group!='unknown' else (ref or {}).get('food_group','unknown'),
                    observation_kind='user_record',weight_status='known' if p.grams is not None else 'unknown'))
            details={}
            for n in NUTRIENTS:
                known=[p['nutrition'][n] for p in components if p['nutrition'][n] is not None]
                details[n]=dict(known_subtotal=round(sum(known),4) if known else None,
                    complete_total=round(sum(known),4) if len(known)==len(components) else None,
                    known_components=len(known),unknown_components=len(components)-len(known),unit=UNITS[n])
            values={n:details[n]['complete_total'] for n in NUTRIENTS}
            food=refs.get(data.food_id)
            body=payload|dict(record_id=rid,revision=revision+1,recorded_at=self.repo.stamp(),
                nutrition=values,food_source=food,allergen_check=self.label_check(data,db),source='user_manual',synthetic=self.planning.settings.synthetic)
            body.update(components=components,nutrition_details=details,observation_kind='user_record',
                data_scope='已记录组成的参照值；份量/食品未知保持unknown，未记录餐次不等于未进食。')
            db.execute('INSERT INTO meal_events(user_id,record_id,revision,request_key,payload_hash,body,created_at) VALUES(1,?,?,?,?,?,?)',
                (rid,revision+1,str(data.idempotency_key),fingerprint,encode(body),self.repo.stamp()))
        return body

    def entries(self,start=None,end=None,db=None,limit=300):
        if db is None:
            with self.store.connect() as conn:return self.entries(start,end,conn,limit)
        rows=[json.loads(r[0]) for r in db.execute('''SELECT body FROM meal_events e WHERE user_id=1
            AND revision=(SELECT MAX(revision) FROM meal_events x WHERE x.record_id=e.record_id) ORDER BY id DESC''')]
        result=[r for r in rows if not r['deleted'] and (not start or r['date']>=str(start)) and (not end or r['date']<=str(end))]
        return result if limit is None else result[:limit]

    def history(self,rid):
        with self.store.connect() as db:return [json.loads(r[0]) for r in db.execute('SELECT body FROM meal_events WHERE record_id=? ORDER BY revision',(rid,))]

    def summary(self,start,end,db=None):
        if start>end or (end-start).days>30:raise AppError(422,'NUTRITION_WINDOW','请选择不超过31天的记录窗口。')
        rows=self.entries(start,end,db,limit=None)
        return self.summary_rows(rows,start,end)

    def summary_rows(self,rows,start,end):
        nutrients={}
        for n in NUTRIENTS:
            parts=[(r.get('nutrition_details') or {}).get(n) or dict(known_subtotal=r['nutrition'].get(n),
                complete_total=r['nutrition'].get(n),known_components=int(r['nutrition'].get(n) is not None),unknown_components=int(r['nutrition'].get(n) is None)) for r in rows]
            known=[p['known_subtotal'] for p in parts if p['known_subtotal'] is not None]
            complete=sum(p['complete_total'] is not None for p in parts)
            nutrients[n]=dict(known_subtotal=round(sum(known),4) if known else None,unit=UNITS[n],
                observed_entries=complete,unknown_entries=len(rows)-complete,
                known_components=sum(p['known_components'] for p in parts),unknown_components=sum(p['unknown_components'] for p in parts),
                complete_total=round(sum(known),4) if rows and complete==len(rows) else None)
        components=[p for r in rows for p in (r.get('components') or [r])]
        groups={g:sum(p['food_group']==g for p in components) for g in {p['food_group'] for p in components}}
        return dict(start_date=str(start),end_date=str(end),recorded_entries=len(rows),
            recorded_days=len({r['date'] for r in rows}),unrecorded_days=(end-start).days+1-len({r['date'] for r in rows}),
            nutrients=nutrients,food_group_entry_counts=groups,missing_is_zero=False,
            observation_kind='user_record',totals_scope='仅记录项小计，不代表全天/整周完整摄入',
            note='按实际记录和明确克数计算；未知摄入保持未知，不推断营养缺口或个体热量限制。')
