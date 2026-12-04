import {test,expect} from '@playwright/test';
import {readFileSync,writeFileSync} from 'node:fs';
const root=process.env.LUCKY24_LIVE_ROOT!;
const count=()=>JSON.parse(readFileSync(root+'/usage.json','utf8')).requests.length;
test('changed implementation blocks stale task recovery and approval without another model call',async({page})=>{
 const before=count();const tasks=(await (await page.request.get('/api/tasks')).json()).tasks;const task=tasks.find((t:{kind:string})=>t.kind==='close_cycle');expect(task.state).toBe('needs_review');expect(task.error_code).toBe('PLAN_STALE');
 expect((await page.request.post('/api/tasks/'+task.id+'/resume')).status()).toBe(409);
 const cycles=await (await page.request.get('/api/planning/rolling/cycles')).json();const next=cycles.find((c:{previous_plan_id:string|null})=>c.previous_plan_id);expect(next.published_version).toBeNull();
 await page.goto('/');await page.getByText(/任务进度 ·/).click();await expect(page.getByText(/原因：PLAN_STALE/).first()).toBeVisible();expect(count()).toBe(before);await page.screenshot({path:root+'/screenshots/mobile-stale-recovery.png'});
 writeFileSync(root+'/browser-stale-recovery-result.json',JSON.stringify({passed:true,model_requests_added:0,task_state:task.state,error_code:task.error_code}));
});
