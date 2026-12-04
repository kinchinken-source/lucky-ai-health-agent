import { expect, test, type Locator, type Page } from "@playwright/test";
import { randomUUID } from "node:crypto";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

const origin = process.env.LUCKY_VALLEY_URL!;
const instance = process.env.LUCKY_VALLEY_INSTANCE!;
const folder = process.env.LUCKY_VALLEY_ARTIFACTS!;

async function capture(page: Page, name: string, focus?: Locator) {
  if (focus) {
    await focus.evaluate(element => element.scrollIntoView({ block: "start" }));
  } else {
    await page.evaluate(() => window.scrollTo(0, 0));
  }
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true);
  await page.screenshot({ path: join(folder, name + ".png") });
}

test("Lucky branding and daily workflow on desktop and mobile", async ({ page, browser }) => {
  mkdirSync(folder, { recursive: true });
  expect((await page.request.get("/api/healthcheck")).status()).toBe(401);
  const setup = new URL(readFileSync(join(instance, "private", "setup-link.txt"), "utf8").trim());
  expect(setup.origin).toBe(origin);
  await page.goto(setup.href);
  await page.getByLabel("密码", { exact: true }).fill(randomUUID());
  await page.getByRole("button", { name: "设置并进入 Lucky" }).click();
  await expect(page.getByText(/Synthetic 合成环境/)).toBeVisible();
  await expect(page).toHaveTitle("Lucky — Your AI Health Companion");
  await expect(page.getByRole("banner").getByRole("link", { name: "Lucky", exact: true })).toBeVisible();
  await expect(page.getByText("Your AI Health Companion", { exact: true })).toBeVisible();

  const health = await (await page.request.get("/api/healthcheck")).json();
  expect(health.synthetic).toBe(true);
  expect(health.tasks_enabled).toBe(true);
  const navigation = page.getByRole("navigation", { name: "主导航" });
  const go = (name: string) => navigation.getByRole("button", { name, exact: true }).click();
  await page.getByLabel("宠物名字").fill("Lucky");
  await page.getByRole("button", { name: "认识我的伙伴" }).click();
  const balance = page.getByTestId("coin-balance");
  await expect(balance).toHaveText(/^\d+$/);
  const startingBalance = await balance.innerText();
  const interactions: string[] = [];
  page.on("request", request => {
    if (request.method() !== "GET") {
      interactions.push(new URL(request.url()).pathname);
    }
  });

  await capture(page, "01-home");
  const frameTiming = await page.evaluate(async () => {
    const timestamps: number[] = [];
    while (timestamps.length < 61) {
      timestamps.push(await new Promise<number>(resolve => requestAnimationFrame(resolve)));
    }
    const deltas = timestamps.slice(1).map((time, index) => time - timestamps[index]).sort((a, b) => a - b);
    return { samples: deltas.length, p50Ms: deltas[29], p95Ms: deltas[56] };
  });
  await page.getByRole("button", { name: "轻拍伙伴" }).click();
  await expect(page.locator(".pet-touch .pet-sprite")).toHaveAttribute("data-pose", "pet");
  await capture(page, "02-pet");
  for (let frame = 1; frame <= 4; frame++) {
    await page.evaluate(() => new Promise(resolve => setTimeout(resolve, 125)));
    await page.screenshot({ path: join(folder, `02-pet-${frame}.png`) });
  }
  await page.getByRole("button", { name: "奔跑", exact: true }).click();
  await expect(page.locator(".pet-touch .pet-sprite")).toHaveAttribute("data-pose", "run");
  await capture(page, "03-run");
  await expect(balance).toHaveText(startingBalance);
  expect(interactions).toEqual([]);
  const motion = page.getByRole("button", { name: "减少动画" });
  await motion.click();
  await expect(motion).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator(".pet-touch .pet-sprite")).toHaveCSS("animation-name", "none");
  await motion.click();

  await go("健康与任务");
  await page.getByLabel("步数", { exact: true }).fill("6543");
  await page.getByLabel("活动卡路里 · kcal").fill("220");
  await page.getByLabel("睡眠时长 · 小时").fill("7.5");
  await page.getByLabel("这是演示数据").check();
  await capture(page, "04-log-entry");
  await page.getByRole("button", { name: "保存记录", exact: true }).click();
  await expect(page.getByRole("button", { name: "已保存", exact: true })).toBeVisible();
  await expect(page.getByText("6,543", { exact: true })).toBeVisible();
  await capture(page, "05-health");

  await go("Lucky 聊天");
  await page.getByLabel("聊天内容").fill("帮我查一下今天记录的步数、活动和睡眠。");
  await page.getByRole("button", { name: "发送消息", exact: true }).click();
  await expect(page.getByText("合成基础设施测试：已查询实际记录，未知不补零。", { exact: true }).first()).toBeVisible();
  await capture(page, "06-chat", page.locator(".chat-card"));
  await page.getByText(/任务进度 ·/).click();
  const archive = page.getByText("查看已保存回复", { exact: true }).first();
  await archive.click();
  await expect(page.getByText("合成基础设施测试：已查询实际记录，未知不补零。", { exact: true })).toHaveCount(2);
  await page.getByText(/任务进度 ·/).click();

  await go("计划中心");
  await page.getByLabel("我确认自己为成年人", { exact: true }).check();
  await page.getByLabel("我需要一般生活习惯支持", { exact: true }).check();
  await page.getByLabel("年龄（可留空）", { exact: true }).fill("34");
  for (const label of ["墙面", "稳固座椅", "已核对器材，未选择表示无器械", "已确认活动经验",
    "已核对一般活动适用范围，个体医学适宜性仍待审", "我确认结构化限制"]) {
    await page.getByLabel(label, { exact: true }).check();
  }
  await page.getByRole("button", { name: "保存画像", exact: true }).click();
  await expect(page.getByText("画像已保存；旧候选可能失效。")).toBeVisible();
  await page.getByLabel("长期目标", { exact: true }).fill("养成规律散步和休息的习惯");
  await capture(page, "07-goal", page.getByRole("heading", { name: "创建首个七日周期" }));
  await page.getByRole("button", { name: "生成七日草稿", exact: true }).click();
  const board = page.getByTestId("rolling-cycle");
  await expect(board).toHaveAttribute("data-plan-state", "awaiting_approval");
  await expect(board.locator(".valley-days > article")).toHaveCount(7);
  await expect(page.getByRole("button", { name: "批准当前七日版本", exact: true })).toBeDisabled();
  await capture(page, "08-plan", board.getByRole("heading").first());
  const evidence = board.getByText("核对本项建议的证据", { exact: true }).first();
  await evidence.click();
  await expect(board.getByText(/个人剂量与医学适宜性：待人工审核/).first()).toBeVisible();
  await capture(page, "09-evidence", evidence);
  const firstDraft = await (await page.request.get("/api/planning/rolling/cycles")).json();
  expect(firstDraft[0].published_version).toBeNull();

  await page.getByLabel("我已逐项审阅当前版本与来源", { exact: true }).check();
  await page.getByRole("button", { name: "批准当前七日版本", exact: true }).click();
  await expect(board).toHaveAttribute("data-plan-state", "published");
  const cycle = (await (await page.request.get("/api/planning/rolling/cycles")).json())[0];
  const slot = cycle.effective_schedule[0].items.find((item: { kind: string }) => item.kind !== "rest").slot_id as string;
  await page.getByLabel("执行情况 " + slot, { exact: true }).selectOption("partial");
  await page.getByLabel("原因 " + slot, { exact: true }).selectOption("time_shortage");
  await page.getByRole("button", { name: "保存槽位执行 " + slot, exact: true }).click();
  await expect(page.getByText("执行记录已保存，修订历史保留。")).toBeVisible();
  await capture(page, "10-execution", page.getByLabel("执行情况 " + slot, { exact: true }));
  for (let day = 0; day < 7; day++) {
    const advanced = await page.request.post("/api/release/advance-day", { data: {}, headers: { Origin: origin } });
    expect(advanced.ok()).toBe(true);
  }
  await page.reload();
  await go("计划中心");
  await page.getByRole("button", { name: new RegExp(cycle.start_date + " 至 " + cycle.end_date) }).click();
  await page.getByRole("button", { name: "生成最终复盘", exact: true }).click();
  await expect(page.getByText("最终复盘已保存，尚未结束周期。")).toBeVisible();
  await page.getByLabel("我已核对复盘的数据缺口").check();
  await page.getByRole("button", { name: "确认结束本周期", exact: true }).click();
  await page.getByRole("button", { name: "生成下一周期草稿", exact: true }).click();
  await expect(page.getByText("下一周期草稿已生成，仍需审批。")).toBeVisible();
  const cycles = await (await page.request.get("/api/planning/rolling/cycles")).json();
  expect(cycles.find((entry: { previous_plan_id: string }) => entry.previous_plan_id === cycle.id).published_version).toBeNull();
  await capture(page, "11-next-cycle", page.getByText("下一周期草稿已生成，仍需审批。"));

  await go("商城");
  await expect(page.getByRole("heading", { name: "幸运小铺" })).toBeVisible();
  await expect(page.locator(".product-card").first()).toBeVisible();
  await capture(page, "12-shop");
  await go("旅行");
  await expect(page.locator(".route-art").first()).toBeVisible();
  await page.getByRole("button", { name: "演示游乐场", exact: true }).click();
  await page.getByLabel("演示阶段").selectOption("adult");
  await page.getByLabel("演示伙伴").selectOption("dog");
  await page.getByRole("button", { name: "重置演示", exact: true }).click();
  await expect(page.getByText("成年 · Lv.17", { exact: true })).toBeVisible();
  await go("旅行");
  await page.getByRole("button", { name: "选择从中原到江城" }).click();
  await page.getByRole("button", { name: "确认启程", exact: true }).click();
  await page.getByRole("button", { name: "增加一站演示步数", exact: true }).click();
  await expect(page.getByText("已抵达 1 / 2 站")).toBeVisible();
  await capture(page, "13-travel");

  const mobile = await browser.newContext({
    storageState: await page.context().storageState(),
    viewport: { width: 390, height: 844 },
    reducedMotion: "reduce",
  });
  const phone = await mobile.newPage();
  await phone.goto(origin);
  await expect(phone.getByTestId("coin-balance")).toBeVisible();
  await expect(phone.locator(".valley-clouds svg").first()).toHaveCSS("animation-name", "none");
  await capture(phone, "14-mobile");
  for (const name of ["健康与任务", "Lucky 聊天", "计划中心", "商城", "旅行"]) {
    await phone.getByRole("navigation", { name: "主导航" }).getByRole("button", { name, exact: true }).click();
    await expect.poll(() => phone.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true);
  }
  await mobile.close();
  writeFileSync(join(folder, "acceptance.json"), JSON.stringify({
    synthetic: true, realModelRequests: 0, desktopWidth: 1440, mobileWidth: 390,
    localPetWriteRequests: 0, planDays: 7, nextPublished: false, idleDesktopAnimation: frameTiming,
  }, null, 2) + "\n");
});
