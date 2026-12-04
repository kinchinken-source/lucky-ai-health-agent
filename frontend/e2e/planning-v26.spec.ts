import {test,expect} from '@playwright/test';
import {mkdirSync,readFileSync,writeFileSync} from 'node:fs';
const root=process.env.LUCKY26_ROOT!,folder=root+'/'+process.env.LUCKY26_CASE!;
const requests=()=>JSON.parse(readFileSync(root+'/usage.json','utf8')).requests.length;
test('V26 real mobile Agent, composed meal, unknown coverage, confirmed Memory, source scope and saved draft',async({page})=>{
 const beforeRun=requests();mkdirSync(folder+'/screenshots',{recursive:true});
 const health=await (await page.request.get('/api/healthcheck')).json();expect(health.synthetic&&health.tasks_enabled&&health.llm_configured).toBe(true);
 expect((await page.request.post('/api/pets',{data:{name:'Synthetic V26',species:'cat'}})).ok()).toBe(true);
 await page.goto('/');await page.getByRole('button',{name:'计划中心',exact:true}).click();
 await page.getByRole('button',{name:'饮食记录与趋势',exact:true}).click();await page.getByRole('button',{name:'添加组合餐食',exact:true}).click();
 const meal=page.getByRole('region',{name:'组合餐食编辑'});await meal.getByLabel('这餐的名称',{exact:true}).fill('合成燕麦与未知配菜');
 await meal.getByRole('combobox',{name:'组成食品参照 1',exact:true}).selectOption('FDC:2346396');await meal.getByLabel('组成克数 1（未知留空）',{exact:true}).fill('40');
 await expect(meal.getByText(/CC0/)).toBeVisible();await meal.getByRole('button',{name:'添加食物组成',exact:true}).click();await meal.getByLabel('组成食物 2',{exact:true}).fill('未称重配菜');
 await meal.getByRole('button',{name:'保存组合餐食',exact:true}).click();await expect(page.getByRole('button',{name:/合成燕麦与未知配菜.*修订1/})).toBeVisible();
 const meals=await (await page.request.get('/api/planning/product/meals')).json();expect(meals).toHaveLength(1);expect(meals[0].nutrition.energy_kcal).toBeNull();expect(meals[0].nutrition_details.energy_kcal.known_subtotal).toBe(152.8);
 await page.getByRole('button',{name:'查看所选日营养小计',exact:true}).click();await expect(page.getByRole('heading',{name:'所选日营养记录小计'})).toBeVisible();await expect(page.getByText('152.8；未知条目 1',{exact:true})).toBeVisible();await page.screenshot({path:folder+'/screenshots/mobile-nutrition.png'});
 await page.getByRole('button',{name:/合成燕麦与未知配菜.*修订1/}).click();await meal.getByLabel('组成克数 1（未知留空）',{exact:true}).fill('50');await meal.getByRole('button',{name:'保存组合餐食',exact:true}).click();await expect(page.getByRole('button',{name:/合成燕麦与未知配菜.*修订2/})).toBeVisible();
 await page.getByRole('button',{name:'近期健康与偏好',exact:true}).click();const insights=page.getByRole('region',{name:'最近健康记录与长期偏好'});await expect(insights.getByText('7日：均值 unknown · 已记录 0 天 · 缺失 7 天').first()).toBeVisible();
 await insights.getByRole('button',{name:'管理长期偏好',exact:true}).click();const memories=insights.getByRole('region',{name:'记忆管理'});await memories.getByRole('combobox',{name:'记忆类型',exact:true}).selectOption('activity');await memories.getByLabel('记忆内容',{exact:true}).fill('偏好舒适步行，活动仍需遵守确认器材与时间');await memories.getByRole('button',{name:'确认保存记忆',exact:true}).click();await expect(memories.getByText('记忆已更新；后续回答会使用最新确认的信息。')).toBeVisible();await page.screenshot({path:folder+'/screenshots/mobile-coverage-memory.png'});
 await page.getByRole('button',{name:'实际训练日志',exact:true}).click();await page.getByLabel('实际训练内容',{exact:true}).fill('合成记录：因时间不足中断熟悉活动，时长未知');await page.getByRole('combobox',{name:'训练情况原因',exact:true}).selectOption('time_shortage');await page.getByRole('combobox',{name:'训练感受',exact:true}).selectOption('appropriate');await page.getByRole('button',{name:'保存训练日志',exact:true}).click();await expect(page.getByText('合成记录：因时间不足中断熟悉活动，时长未知')).toBeVisible();
 await page.getByRole('button',{name:'Lucky 聊天',exact:true}).click();await page.getByLabel('聊天内容').fill('请先查询我的健康记录、确认偏好和训练原因，再建立初学者力量与耐力结合的七日计划需求卡片。我34岁，是成年人，从2026-11-14开始，七日可用分钟30、0、30、0、25、20、0，第1、3、5、6日有空，有墙、稳固椅子、哑铃和自行车。不喜欢骑行，明确排除cycle_easy，偏好walk_comfortable。没有已知食物过敏，请先给我确认卡片，不要批准。');await page.getByRole('button',{name:'发送消息',exact:true}).click();
 const intake=page.getByRole('region',{name:'健康计划需求确认'}).last();await expect(intake).toBeVisible({timeout:140000});
 await intake.getByLabel('我确认自己是成年人',{exact:true}).check();await intake.getByLabel('我确认这些信息，用于一般生活习惯支持',{exact:true}).check();await intake.getByLabel('我已核对一般活动适用范围；未知适宜性仍需复核',{exact:true}).check();
 await page.screenshot({path:folder+'/screenshots/mobile-chat-intake.png'});await intake.getByRole('button',{name:'确认信息并生成草稿',exact:true}).click();
 const cycleView=page.getByTestId('rolling-cycle');await expect(cycleView).toBeVisible({timeout:150000});
 const cycles=await (await page.request.get('/api/planning/rolling/cycles')).json();expect(cycles).toHaveLength(1);let cycle=cycles[0];expect(cycle.published_version).toBeNull();expect(['awaiting_approval','needs_review']).toContain(cycle.status);
 expect(cycle.latest_draft.input_snapshot.profile.structured_constraints.excluded_activity_ids).toContain('cycle_easy');expect(cycle.latest_draft.selections.every((s:{catalog_id:string})=>s.catalog_id!=='cycle_easy')).toBe(true);
 const evidence=page.getByText('核对本项建议的证据',{exact:true}).first();await evidence.click();await expect(page.getByText(/个人剂量与医学适宜性：待人工审核/).first()).toBeVisible();await expect(page.getByText(/来源更新：/).first()).toBeVisible();await page.screenshot({path:folder+'/screenshots/mobile-draft-evidence.png'});
 // An operator edit preserves pending prose; it never silently clears review issues.
 const reasons=page.getByLabel(/^待复核理由 /);if(await reasons.count()){
  const input=reasons.first();await input.fill('合成操作者的修改理由，仍待人工审阅');await page.getByRole('button',{name:'保存候选修改',exact:true}).click();await expect(page.getByText('新候选已保存，需重新审阅。')).toBeVisible();
 }
 cycle=await (await page.request.get('/api/planning/rolling/cycles/'+cycle.id)).json();expect(cycle.published_version).toBeNull();expect(cycle.status).toBe('needs_review');
 const before=requests();await page.reload();await page.getByRole('button',{name:'计划中心',exact:true}).click();await page.getByRole('button',{name:/2026-11-14 至 2026-11-20/}).click();await expect(page.getByTestId('rolling-cycle')).toBeVisible();expect(requests()).toBe(before);
 expect(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth+2)).toBe(true);
 writeFileSync(folder+'/browser-product-result.json',JSON.stringify({passed:true,synthetic:true,plan_id:cycle.id,published_version:null,status:cycle.status,actual_model_requests:requests()-beforeRun,model_requests_after:requests(),health_review:'pending'},null,2));
});
