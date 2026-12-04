import {render,screen,fireEvent,waitFor,cleanup} from '@testing-library/react';
import {afterEach,beforeEach,it,expect,vi} from 'vitest';
import TaskPanel from './TaskPanel';
import {api} from './api';
vi.mock('./api',()=>({api:vi.fn()}));
beforeEach(()=>{vi.mocked(api).mockReset();});afterEach(()=>cleanup());
it('shows persisted reply and opens the corresponding draft without approving it',async()=>{
 vi.mocked(api).mockResolvedValue({tasks:[{id:'t1',kind:'intake_confirm',state:'awaiting_approval',cancel_requested:0,error_code:null,result:{plan_id:'p1',reply:'合成已保存回复'}}]});const open=vi.fn();render(<TaskPanel onOpenPlan={open}/>);
 await screen.findByText('确认需求并规划 · 草稿已就绪 · 等待审批');fireEvent.click(screen.getByText('打开对应计划'));expect(open).toHaveBeenCalledWith('p1');expect(vi.mocked(api).mock.calls.every(([path])=>path==='/tasks')).toBe(true);
});
it('cancels using the same durable task and retains backend refusal on unsafe resume',async()=>{
 let cancelled=false;
 vi.mocked(api).mockImplementation(async(path)=>{if(path.endsWith('/cancel')){cancelled=true;return {};}if(path.endsWith('/resume'))throw Error('模型请求结果未知，不能自动重复收费');return {tasks:[{id:'t2',kind:'chat',state:cancelled?'cancelled':'queued',error_code:null,cancel_requested:cancelled?1:0}]};});
 render(<TaskPanel onOpenPlan={()=>{}}/>);fireEvent.click(await screen.findByText('取消此任务'));await screen.findByText('聊天任务 · 已取消');fireEvent.click(screen.getByText('恢复原任务'));await screen.findByText('模型请求结果未知，不能自动重复收费');expect(api).toHaveBeenCalledWith('/tasks/t2/cancel',{method:'POST'});expect(api).toHaveBeenCalledWith('/tasks/t2/resume',{method:'POST'});
});
