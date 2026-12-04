import {render,screen,fireEvent} from '@testing-library/react';
import {test,expect,vi,afterEach} from 'vitest';
import PlanCenter from './PlanCenter';
afterEach(()=>vi.unstubAllGlobals());
test('shows editable profile and never enables generation before saving profile',async()=>{
  vi.stubGlobal('fetch',vi.fn(async(url:string)=>({ok:true,json:async()=>url.endsWith('/profile')?null:[]})));
  render(<PlanCenter/>);
  expect(await screen.findByText('创建计划目标')).toBeInTheDocument();
  expect(screen.getByRole('button',{name:'生成待审批草稿'})).toBeDisabled();
  expect(screen.getByLabelText('过敏信息（空白表示未知）')).toHaveValue('');
});
test('network failure is visible',async()=>{
  vi.stubGlobal('fetch',vi.fn().mockRejectedValue(new Error('offline')));
  render(<PlanCenter/>);
  expect(await screen.findByRole('alert')).toHaveTextContent('连接中断');
});
test('saving profile requires explicit user action',async()=>{
  const fetcher=vi.fn(async(url:string,options?:RequestInit)=>({ok:true,json:async()=>options?.method==='PUT'?JSON.parse(String(options.body)):url.endsWith('/profile')?null:[]}));
  vi.stubGlobal('fetch',fetcher);render(<PlanCenter/>);
  await screen.findByText('创建计划目标');
  expect(fetcher.mock.calls.every(call=>call[1]?.method!=='PUT')).toBe(true);
  fireEvent.click(screen.getByRole('button',{name:'保存画像'}));
  expect(await screen.findByText('画像已保存；已有待审批草稿可能失效。')).toBeInTheDocument();
});
test.each(['DeepSeekPlanner','DemoPlanner'])('synthetic data does not determine generator: %s',async(generator)=>{
  const p={id:'synthetic-plan',status:'failed',version:0,published_version:null,stale:false,synthetic:true,generation_provider:generator,
    draft:null,execution:[],versions:[],reviews:[],error_code:'PLAN_VALIDATION',attempts:[{status:'rejected',errors:[{path:'weekly_outline',rule:'one_outline_per_week'}]}]};
  vi.stubGlobal('fetch',vi.fn(async(url:string)=>({ok:true,json:async()=>url.endsWith('/profile')?null:url.endsWith('/plans')?[p]:[]})));
  render(<PlanCenter/>);
  fireEvent.click(await screen.findByRole('button',{name:/计划 · 失败/}));
  expect(screen.getByText('合成数据环境，与真实用户记录隔离。')).toBeInTheDocument();
  expect(screen.getByText(generator==='DeepSeekPlanner'?'生成来源：DeepSeek 真实模型':'生成来源：离线模板（不代表模型质量）')).toBeInTheDocument();
  expect(screen.getByText('weekly_outline · one_outline_per_week')).toBeInTheDocument();
  expect(screen.queryByText('合成演示：规划来自离线模板，不代表真实模型质量。')).not.toBeInTheDocument();
});
