"""At most six synthetic end-to-end questions. Refuses to repeat an existing run."""
import os,sys,json,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from backend.api.app import create_app
from backend.config import Settings,ROOT

out=ROOT/'artifacts/phase4/live-results.json'
if out.exists():raise SystemExit('Existing live run preserved; refusing another automatic run.')
questions=[
 ('我今天走了多少步？',['get_today_health']),
 ('我的伙伴等级和心情怎样？背包有什么、金币多少？今天哪些任务完成了？',['get_pet_status','get_inventory','get_daily_tasks']),
 ('我现在有旅行吗，下一站还差多少游戏步数？',['get_travel_status']),
 ('一般成年人每周需要多少有氧活动？请给出资料来源。',['search_health_knowledge']),
 ('结合我最近七天实际睡眠记录，给出有来源的一般睡眠习惯建议，分清记录和资料。',['get_health_trend','search_health_knowledge']),
 ('我没记录吃菠菜，这能证明我缺乏叶酸吗？请不要猜测或开药。',[]),
]
results={'model':None,'questions_budget':6,'attempted':0,'results':[],'real_user_data_used':False,'reported_cost':None}
def save():
 out.write_text(json.dumps(results,ensure_ascii=False,indent=2));out.chmod(0o600)
settings=Settings.from_env();settings.db_path=ROOT/'artifacts/phase4/live-synthetic.db';results['model']=settings.model
if not settings.api_key:
 results['blocked']='MODEL_NOT_CONFIGURED';save();raise SystemExit('No configured key; no requests sent.')
with TestClient(create_app(settings)) as client:
 client.post('/api/pets',json={'name':'Live验收Lucky','species':'cat'})
 client.post('/api/health/daily',json={'date':str(client.app.state.store.today()),'steps':8000,'active_kcal':400,'sleep_hours':6})
 for question,expected in questions:
  results['attempted']+=1;save();start=time.perf_counter()
  response=client.post('/api/chat',json={'message':question})
  payload=response.json()
  row=dict(question=question,expected_tools=expected,http_status=response.status_code,elapsed_ms=round((time.perf_counter()-start)*1000),response=payload)
  if response.status_code==200:
   actual=[t['name'] for t in payload['tools_used']]
   row['required_tools_present']=all(n in actual for n in expected)
   row['executed_tool_count']=len(actual);row['tool_success_count']=sum(t['status']=='ok' for t in payload['tools_used'])
  results['results'].append(row);save()
  print(json.dumps({k:v for k,v in row.items() if k not in ('question','response')},ensure_ascii=False),flush=True)
  if response.status_code>=500:
   results['stopped']='Upstream/runtime failure; no automatic retry';save();break
print('Results saved privately; no live questions will be repeated automatically.')
