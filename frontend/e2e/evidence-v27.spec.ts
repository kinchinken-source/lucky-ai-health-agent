import {test,expect} from '@playwright/test';
test('expanded real RAG preserves scope and pending review on mobile after reload',async({page,request})=>{
 const health=await (await request.get('/api/healthcheck')).json();expect(health.synthetic).toBe(true);
 const kb=await (await request.get('/api/knowledge/status')).json();expect(kb.kb_version).toBe('health-v27-evidence-20261117');expect(kb.index_ready).toBe(true);
 await request.post('/api/pets',{data:{name:'合成伙伴',species:'cat'}});
 await page.goto('/');await page.getByRole('button',{name:'Lucky 聊天',exact:true}).click();
 await page.getByLabel('聊天内容').fill('一般运动热身有哪些资料？');await page.getByRole('button',{name:'发送消息'}).click();
 await expect(page.locator('.sources').last()).toBeVisible({timeout:60000});
 await expect(page.locator('.evidence-note').last()).toContainText('引用存在不等于结论受到支持');
 await expect(page.locator('.sources').last()).toContainText('取得范围：');
 await expect(page.locator('.sources').last()).toContainText('来源人群：');
 await page.reload();await page.getByRole('button',{name:'Lucky 聊天',exact:true}).click();
 await expect(page.locator('.sources').last()).toBeVisible();
 expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
 await page.screenshot({path:process.env.LUCKY_EVIDENCE_TEST_ROOT+'/evidence-mobile.png',fullPage:true});
});
