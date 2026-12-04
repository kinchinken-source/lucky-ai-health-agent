import {fireEvent, render, screen, waitFor} from '@testing-library/react';
import {afterEach, expect, test, vi} from 'vitest';
import RollingPlanCenter from './RollingPlanCenter';

afterEach(()=>vi.unstubAllGlobals());

function cycle(status='awaiting_approval'){
  const days=Array.from({length:7},(_,i)=>({day:i+1,date:`2026-11-${String(9+i).padStart(2,'0')}`,assigned_plan_version:status==='published'?1:undefined,
    items:[{slot_id:`2026-11-${String(9+i).padStart(2,'0')}:main`,kind:i===0?'activity':'rest',title:i===0?'舒适步行':'休息',instruction:'受控说明',minutes:i===0?15:0,evidence_ids:['e1']}]}));
  const draft={goal_id:'goal-1',title:'七日草稿',days,selections:[{slot_id:'2026-11-09:main',catalog_id:'easy_walk',action_type:'activity',ingredient_id:null,reason_code:'general_principle',rationale:'',evidence_ids:['e1']}],weekly_summary:{overview:'本周期概览',planned_minutes:15},execution_summary:null,review:{review_issues:status==='needs_review'?[{rule:'unverified_prose'}]:[]}};
  return {id:'cycle-1',start_date:'2026-11-09',end_date:'2026-11-15',timezone:'Asia/Shanghai',phase:status==='published'?'active':'planning',effective_phase:status==='published'?'active':'planning',revision:1,version:1,published_version:status==='published'?1:null,status,stale:false,latest_draft:draft,approved_plan:status==='published'?draft:null,effective_schedule:status==='published'?days:[],execution:[],reviews:[],generation_id:'generation-1',snapshot_digest:'a'.repeat(64),final_review_id:null};
}

function setup(list:ReturnType<typeof cycle>[], failCreate=false, legacyPlans:{plan_id:string;published_version:number}[]=[]){
  const posts:{url:string;body:Record<string,unknown>}[]=[];
  let createFailed=false;
  const fetcher=vi.fn(async(url:string,options?:RequestInit)=>{
    if(options?.method&&options.method!=='GET'){
      const body=JSON.parse(String(options.body));posts.push({url,body});
      if(url.endsWith('/legacy-transition'))return {ok:true,json:async()=>({previous_plan_id:body.selected_plan_id,confirmed_review_id:'bridge-1',confirmations:body.confirmations})};
      if(url.endsWith('/goals'))return {ok:true,json:async()=>({id:'goal-1'})};
      if(url.endsWith('/cycles')){
        if(failCreate&&!createFailed){createFailed=true;throw new Error('synthetic network interruption');}
        list=[cycle()];return {ok:true,json:async()=>list[0]};
      }
      return {ok:true,json:async()=>list[0]};
    }
    let body:unknown=[];
    if(url.endsWith('/healthcheck'))body={today:'2026-11-09',timezone:'Asia/Shanghai',synthetic:true};
    if(url.endsWith('/profile'))body={version:1,adult_confirmed:true,general_lifestyle_confirmed:true,available_minutes:[20,20,0,20,20,20,0]};
    if(url.endsWith('/rolling/cycles'))body=list;
    if(url.endsWith('/legacy-transition'))body={plans:legacyPlans,bridge:null,stale:false};
    if(url.endsWith('/catalog'))body={items:{easy_walk:{title:'舒适步行',action_type:'activity',topic:'activity'}},ingredients:{}};
    if(url.endsWith('/evidence'))body=[{id:'e1',title:'一般原则',url:'https://example.org/source'}];
    return {ok:true,json:async()=>body};
  });
  vi.stubGlobal('fetch',fetcher);render(<RollingPlanCenter/>);return posts;
}

test('new workflow keeps unknown execution empty until user explicitly reports it',async()=>{
  const posts=setup([cycle('published')]);
  fireEvent.click(await screen.findByRole('button',{name:/2026-11-09 至 2026-11-15.*周期执行中/}));
  const save=screen.getByRole('button',{name:'保存槽位执行 2026-11-09:main'});
  expect(save).toBeDisabled();expect(screen.getByLabelText('实际分钟 2026-11-09:main')).toHaveValue(null);
  fireEvent.change(screen.getByLabelText('执行情况 2026-11-09:main'),{target:{value:'completed'}});
  fireEvent.click(save);
  await waitFor(()=>expect(posts.some(p=>p.url.endsWith('/executions'))).toBe(true));
  const body=posts.find(p=>p.url.endsWith('/executions'))!.body;
  expect(body.actual_minutes).toBeNull();expect(body.difficulty).toBeNull();expect(body.expected_revision).toBe(0);
});

test('review checkbox does not bypass an unresolved review gate',async()=>{
  setup([cycle('needs_review')]);
  fireEvent.click(await screen.findByRole('button',{name:/2026-11-09 至 2026-11-15/}));
  fireEvent.click(screen.getByLabelText('我已逐项审阅当前版本与来源'));
  expect(screen.getByRole('button',{name:'批准当前七日版本'})).toBeDisabled();
  expect(screen.getByRole('alert')).toHaveTextContent('unverified_prose');
});

test('explicit goal domain and horizon survive retry with the same cycle request key',async()=>{
  const posts=setup([],true);
  await screen.findByText('合成环境，离线模板不代表真实模型规划质量。');
  fireEvent.change(screen.getByLabelText('主要目标领域'),{target:{value:'nutrition'}});
  fireEvent.change(screen.getByLabelText('长期目标期限（周，可留空）'),{target:{value:'12'}});
  fireEvent.click(screen.getByRole('button',{name:'生成七日草稿'}));
  await screen.findByRole('alert');
  fireEvent.click(screen.getByRole('button',{name:'生成七日草稿'}));
  await screen.findByText('七日草稿已保存，等待逐项审阅。');
  const goals=posts.filter(p=>p.url.endsWith('/goals'));
  const cycles=posts.filter(p=>p.url.endsWith('/cycles'));
  expect(goals).toHaveLength(1);expect(goals[0].body.primary_domain).toBe('nutrition');
  expect(goals[0].body.target_horizon).toEqual({kind:'duration',weeks:12,anchor_date:'2026-11-09'});
  expect(cycles).toHaveLength(2);expect(cycles[0].body.idempotency_key).toBe(cycles[1].body.idempotency_key);
  expect(cycles[0].body.weeks).toBeUndefined();
});

test('legacy plans require explicit dates, all confirmations and a chosen predecessor',async()=>{
  const posts=setup([],false,[{plan_id:'old-a',published_version:1},{plan_id:'old-b',published_version:2}]);
  const confirm=await screen.findByRole('button',{name:'确认历史计划衔接'});
  expect(confirm).toBeDisabled();expect(screen.getByRole('button',{name:'生成七日草稿'})).toBeDisabled();
  expect(screen.getByLabelText('最后生效日期 old-a')).toHaveValue('');
  for(const id of ['old-a','old-b']){
    fireEvent.change(screen.getByLabelText('最后生效日期 '+id),{target:{value:'2026-11-08'}});
    fireEvent.click(screen.getByLabelText('我确认历史计划 '+id+' 已结束'));
  }
  expect(confirm).toBeDisabled();
  fireEvent.change(screen.getByLabelText('最后使用的历史计划'),{target:{value:'old-b'}});
  fireEvent.click(confirm);
  await screen.findByText('历史结束情况已确认；原计划与按天记录完整保留。');
  const bridge=posts.find(p=>p.url.endsWith('/legacy-transition'))!.body;
  expect(bridge.selected_plan_id).toBe('old-b');expect(bridge.confirmations).toHaveLength(2);
  expect(screen.getByRole('button',{name:'生成七日草稿'})).toBeEnabled();
  fireEvent.click(screen.getByRole('button',{name:'生成七日草稿'}));
  await screen.findByText('七日草稿已保存，等待逐项审阅。');
  const creation=posts.find(p=>p.url.endsWith('/cycles'))!.body;
  expect(creation.previous_plan_id).toBe('old-b');expect(creation.confirmed_review_id).toBe('bridge-1');
});
