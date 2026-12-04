import {test,expect} from '@playwright/test';
test('real-model saved research candidate remains unapproved with scope and references on mobile',async({page,request})=>{
 const health=await (await request.get('/api/healthcheck')).json();expect(health.synthetic).toBe(true);
 const cycles=await (await request.get('/api/planning/rolling/cycles')).json();expect(cycles).toHaveLength(1);
 const cycle=cycles[0];expect(cycle.stale).toBe(false);expect(cycle.published_version).toBeNull();expect(cycle.latest_draft.research.references.length).toBeGreaterThan(0);
 await request.post('/api/pets',{data:{name:'合成研究伙伴',species:'cat'}});
 await page.goto('/');await page.getByRole('button',{name:'计划中心',exact:true}).click();
 await page.getByRole('button',{name:/2026-11-17 至 2026-11-23/}).click();
 const research=page.getByRole('region',{name:'计划研究依据'});await expect(research).toBeVisible();
 await expect(research).toContainText('不能作为已核对行动证据');await expect(research).toContainText('europe_pmc');
 await research.locator('summary').first().click();await expect(research).toContainText('阅读范围');await expect(research).toContainText('人群');
 await expect(page.getByRole('button',{name:'批准当前七日版本',exact:true})).toBeDisabled();
 await page.reload();await page.getByRole('button',{name:'计划中心',exact:true}).click();await page.getByRole('button',{name:/2026-11-17 至 2026-11-23/}).click();
 await expect(page.getByRole('region',{name:'计划研究依据'})).toBeVisible();
 expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
 await page.screenshot({path:process.env.LUCKY_RESEARCH_BROWSER_ROOT+'/research-plan-mobile.png',fullPage:true});
 const after=await (await request.get('/api/planning/rolling/cycles')).json();expect(after[0].published_version).toBeNull();expect(after[0].version).toBe(cycle.version);
});
