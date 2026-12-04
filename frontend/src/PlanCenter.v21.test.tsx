import {render,screen,fireEvent} from '@testing-library/react';
import {test,expect,vi,afterEach} from 'vitest';
import PlanCenter from './PlanCenter';
afterEach(()=>vi.unstubAllGlobals());

function fixture(status='needs_review'){
  return {id:'synthetic-slot-plan',status,version:1,published_version:null,stale:false,synthetic:true,generation_provider:'SlotDemoPlanner',
    goal:{start_date:'2026-11-09'},attempts:[],execution:[],versions:[],reviews:[],error_code:null,
    draft:{contract_version:'planning-v2.1',title:'七日习惯草稿',applicability:'合成测试',uncertainties:['待审阅'],weekly_outline:['第一周'],
      review:{review_issues:status==='needs_review'?[{path:'selections.0.rationale',rule:'unverified_prose'}]:[],scientific_review:'pending'},
      selections:[{slot_id:'2026-11-09:main',catalog_id:'easy_walk',action_type:'activity',ingredient_id:null,reason_code:'time_fit',rationale:'未知断言',evidence_ids:['e1']}],
      days:[{day:1,items:[{kind:'activity',title:'舒适步行',instruction:'受控说明',minutes:15,evidence_ids:['e1'],support:'needs_review'}]}]}};
}
function setup(status='needs_review'){
  const p=fixture(status);
  const fetcher=vi.fn(async(url:string,options?:RequestInit)=>({ok:true,json:async()=>{
    if(options?.method==='PUT')return p;
    if(url.endsWith('/profile'))return null;
    if(url.endsWith('/plans'))return [p];
    if(url.endsWith('/catalog'))return {items:{easy_walk:{title:'舒适步行',action_type:'activity',topic:'activity'}},ingredients:{},reasons:{time_fit:'符合时间'}};
    return [];
  }}));vi.stubGlobal('fetch',fetcher);render(<PlanCenter/>);return fetcher;
}

test('unresolved review cannot be approved even with checkbox and generated times are readonly',async()=>{
  setup();fireEvent.click(await screen.findByRole('button',{name:/七日习惯草稿 · 待复核/}));
  fireEvent.click(screen.getByLabelText('我已逐项审阅资料、时间安排、个人限制与不确定性'));
  expect(screen.getByRole('button',{name:'批准并发布计划'})).toBeDisabled();
  expect(screen.queryByLabelText('第1天安排1')).not.toBeInTheDocument();
  expect(screen.getByText('selections.0.rationale · unverified_prose')).toBeInTheDocument();
});

test('structured edits send only selections and version to slot endpoint',async()=>{
  const fetcher=setup();fireEvent.click(await screen.findByRole('button',{name:/七日习惯草稿 · 待复核/}));
  fireEvent.change(screen.getByLabelText('待复核文字 1'),{target:{value:''}});
  fireEvent.click(screen.getByRole('button',{name:'保存草稿修改'}));
  await screen.findByText('修改已保存为新草稿版本，需重新审阅。');
  const sent=fetcher.mock.calls.find(c=>c[0].endsWith('/slots'))!;
  const body=JSON.parse(String(sent[1]?.body));expect(body.version).toBe(1);
  expect(body.output.selections[0].rationale).toBe('');expect(body.draft).toBeUndefined();
  expect(body.output.selections[0].minutes).toBeUndefined();
});
