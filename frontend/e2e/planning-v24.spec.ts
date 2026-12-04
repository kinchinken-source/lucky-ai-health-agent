import {test,expect} from '@playwright/test';
import {writeFileSync,readFileSync,mkdirSync} from 'node:fs';
const root=process.env.LUCKY24_LIVE_ROOT!;
const count=()=>JSON.parse(readFileSync(root+'/usage.json','utf8')).requests.length;
function clock(day:number){writeFileSync(root+'/mobile-clock.json',JSON.stringify({now:new Date(Date.UTC(2026,10,10+day,12)).toISOString()}));}
test('V24 durable real mobile Agent: chat → confirmed draft → edit → approve → seven days → review → next approval',async({page})=>{
 const health=await (await page.request.get('/api/healthcheck')).json();expect(health.synthetic).toBe(true);expect(health.agent_product_enabled).toBe(true);expect(health.llm_configured).toBe(true);
 expect(health.tasks_enabled).toBe(true);clock(0);mkdirSync(root+'/screenshots',{recursive:true});
 const current=await (await page.request.get('/api/pets/current')).json();if(!current.pet)expect((await page.request.post('/api/pets',{data:{name:'合成 Lucky 移动端',species:'cat'}})).ok()).toBe(true);
 await page.goto('/');await page.getByRole('button',{name:'Lucky 聊天',exact:true}).click();
 await page.getByLabel('聊天内容').fill('请为我创建初学者基础力量习惯的七日计划需求。我34岁，是成年人，从2026-11-10开始；第1、3、5、6日有空，七日可用分钟是30、0、30、0、25、20、0。只有熟悉的哑铃、稳固椅子和墙面，没有已知食物过敏或特殊饮食限制。请先查档案，再给我需求确认卡片，暂不审批。');
 await page.getByRole('button',{name:'发送消息',exact:true}).click();
 const intake=page.getByRole('region',{name:'健康计划需求确认'}).last();
 // section's accessible name is exposed as a region via aria-label.
 await expect(intake).toBeVisible({timeout:120000});
 await intake.getByLabel('我确认自己是成年人',{exact:true}).check();await intake.getByLabel('我确认这些信息，用于一般生活习惯支持',{exact:true}).check();await intake.getByLabel('我已核对一般活动适用范围；未知适宜性仍需复核',{exact:true}).check();
 await intake.getByLabel('同时记住本次长期目标',{exact:true}).check();
 await page.screenshot({path:root+'/screenshots/mobile-chat-intake.png'});
 await intake.getByRole('button',{name:'确认信息并生成草稿',exact:true}).click();
 await page.getByText(/任务进度 ·/).click();await expect(page.getByText('草稿已就绪 · 等待审批',{exact:false}).first()).toBeVisible({timeout:10000});
 const selected=page.getByTestId('rolling-cycle');await expect(selected).toBeVisible({timeout:120000});
 let cycles=await (await page.request.get('/api/planning/rolling/cycles')).json();expect(cycles).toHaveLength(1);const id=cycles[0].id;expect(cycles[0].published_version).toBeNull();expect(cycles[0].latest_draft.input_snapshot.profile.available_minutes).toEqual([30,0,30,0,25,20,0]);expect(cycles[0].latest_draft.days.map((d:{items:{minutes:number}[]})=>d.items.reduce((n,i)=>n+i.minutes,0))).toEqual([30,0,30,0,25,20,0]);
 // An explicit user edit is retained as a new candidate. Unreviewed prose is removed by the synthetic operator, not silently by the product.
 const choices=page.getByLabel(/^槽位选择 /);await expect(choices.first()).toBeVisible();
 const second=choices.nth(1);const options=await second.locator('option').evaluateAll(es=>es.map(e=>(e as HTMLOptionElement).value));const value=await second.inputValue();if(options.some(v=>v!==value))await second.selectOption(options.find(v=>v!==value)!);
 for(const text of await page.getByLabel(/^待复核理由 /).all())if(await text.inputValue())await text.fill('');
 await page.getByRole('button',{name:'保存候选修改',exact:true}).click();await expect(page.getByText('新候选已保存，需重新审阅。')).toBeVisible();
 await page.getByLabel('我已逐项审阅当前版本与来源',{exact:true}).check();await page.getByRole('button',{name:'批准当前七日版本',exact:true}).click();await expect(selected.getByRole('heading',{name:/周期执行中.*已批准/})).toBeVisible();
 await page.getByRole('button',{name:'实际训练日志',exact:true}).click();await page.getByLabel('实际训练内容',{exact:true}).fill('合成训练日志：做了熟悉的哑铃动作，未记录时长');await page.getByRole('button',{name:'保存训练日志',exact:true}).click();await expect(page.getByText('合成训练日志：做了熟悉的哑铃动作，未记录时长')).toBeVisible();await page.getByRole('button',{name:'实际训练日志',exact:true}).click();
 for(let day=0;day<7;day++){
  clock(day);await page.reload();await page.getByRole('button',{name:'计划中心',exact:true}).click();await page.getByRole('button',{name:/2026-11-10 至 2026-11-16/}).click();
  const cycle=await (await page.request.get('/api/planning/rolling/cycles/'+id)).json();const date=`2026-11-${10+day}`;const items=cycle.effective_schedule[day].items.filter((x:{kind:string})=>x.kind!=='rest');
  for(let j=0;j<items.length;j++){
   const slot=items[j].slot_id;const state=day===2&&j===1?'partial':day===4&&j===1?'skipped':'completed';
   await page.getByLabel('执行情况 '+slot,{exact:true}).selectOption(state);
   if(state==='partial'){await page.getByLabel('原因 '+slot,{exact:true}).selectOption('time_shortage');await page.getByLabel('实际分钟 '+slot,{exact:true}).fill('3');}
   if(state==='skipped')await page.getByLabel('执行情况 '+slot,{exact:true}).locator('xpath=ancestor::form').getByLabel('本次为主动休息').check();
   await page.getByRole('button',{name:'保存槽位执行 '+slot,exact:true}).click();await expect(page.getByText('执行记录已保存，修订历史保留。')).toBeVisible();
  }
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth+2)).toBe(true);
 }
 // Actual nutrition logging and unknown coverage on the same formal frontend.
 await page.getByRole('button',{name:'饮食记录与趋势',exact:true}).click();await page.getByLabel('食物名称',{exact:true}).fill('合成家常混合餐');await page.getByLabel('份量描述',{exact:true}).fill('份量未知');await page.getByRole('button',{name:'保存实际餐食',exact:true}).click();await expect(page.getByRole('button',{name:/合成家常混合餐.*修订1/})).toBeVisible();
 clock(7);await page.reload();await page.getByRole('button',{name:'计划中心',exact:true}).click();await page.getByRole('button',{name:/2026-11-10 至 2026-11-16/}).click();await page.getByRole('button',{name:'生成最终复盘',exact:true}).click();await expect(page.getByRole('button',{name:'确认结束本周期',exact:true})).toBeVisible({timeout:120000});
 if(await page.getByRole('button',{name:'显式重试复盘解释（最多一次）'}).isVisible())await page.getByRole('button',{name:'显式重试复盘解释（最多一次）'}).click();
 await expect(page.getByRole('heading',{name:'AI 复盘解释 · 待人工核对'})).toBeVisible({timeout:120000});await page.getByLabel('我已核对复盘的数据缺口',{exact:true}).check();await page.getByLabel('结束后提出下一周期候选（仍需另行审批）',{exact:true}).check();await page.getByRole('button',{name:'确认结束本周期',exact:true}).click();await expect(page.getByText('下一周期候选已提出，尚未批准。')).toBeVisible({timeout:120000});
 cycles=await (await page.request.get('/api/planning/rolling/cycles')).json();expect(cycles).toHaveLength(2);let next=cycles.find((c:{previous_plan_id:string})=>c.previous_plan_id===id);expect(next.published_version).toBeNull();expect(next.latest_draft.execution_summary.reason_counts.time_shortage).toBe(1);expect(next.latest_draft.execution_summary.reason_counts.active_rest).toBe(1);
 for(const text of await page.getByLabel(/^待复核理由 /).all())if(await text.inputValue())await text.fill('');
 if(await page.getByRole('button',{name:'保存候选修改',exact:true}).isEnabled()){await page.getByRole('button',{name:'保存候选修改',exact:true}).click();await expect(page.getByText('新候选已保存，需重新审阅。')).toBeVisible();}
 await page.getByLabel('我已逐项审阅当前版本与来源',{exact:true}).check();if(await page.getByLabel('我确认上一周期数据不完整',{exact:true}).isVisible())await page.getByLabel('我确认上一周期数据不完整',{exact:true}).check();await page.getByRole('button',{name:'批准当前七日版本',exact:true}).click();await expect(selected.getByRole('heading',{name:/周期执行中.*已批准/})).toBeVisible();
 const before=count();await page.reload();await page.getByRole('button',{name:'计划中心',exact:true}).click();await page.getByRole('button',{name:/2026-11-17 至 2026-11-23/}).click();expect(count()).toBe(before);
 await page.getByRole('button',{name:'持续进度',exact:true}).click();await expect(page.getByRole('heading',{name:'长期目标与周期进度'})).toBeVisible();await expect(page.getByText(/实际记录覆盖：/).first()).toBeVisible();await page.screenshot({path:root+'/screenshots/mobile-rolling-progress.png'});
 await page.getByRole('button',{name:'文献检索与证据',exact:true}).click();await page.getByRole('button',{name:'检索来源',exact:true}).click();await expect(page.getByText(/研究人群：/).first()).toBeVisible({timeout:60000});await page.screenshot({path:root+'/screenshots/mobile-evidence.png'});
 expect(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth+2)).toBe(true);
 const tasks=(await (await page.request.get('/api/tasks')).json()).tasks;expect(tasks.some((t:{kind:string;state:string})=>t.kind==='close_cycle'&&t.state==='awaiting_approval')).toBe(true);
 writeFileSync(root+'/browser-product-result.json',JSON.stringify({passed:true,synthetic:true,initial_plan_id:id,next_plan_id:next.id,request_count:count(),human_scientific_review:'pending'},null,2));
});
