import { test, expect, type Page } from "@playwright/test";
async function home(page: Page) {
  await page.getByRole("button", { name: "我的伙伴", exact: true }).click();
}
async function records(page: Page) {
  await page.getByRole("button", { name: "健康与任务", exact: true }).click();
  await page.getByRole("button", { name: "健康记录", exact: true }).click();
}
async function tasks(page: Page) {
  await page.getByRole("button", { name: "健康与任务", exact: true }).click();
  await page.getByRole("button", { name: "每日任务", exact: true }).click();
}
test("desktop: growth, awards, appearance, isolation and persistent SQLite", async ({
  page,
}) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/");
  await expect(page.getByText("遇见你的新伙伴")).toBeVisible();
  await page.getByRole("button", { name: "猫咪", exact: true }).click();
  await page.getByLabel("宠物名字").fill("Lucky");
  const creation = page.waitForResponse(
    (r) => r.url().endsWith("/api/pets") && r.request().method() === "POST",
    { timeout: 15000 },
  );
  await page.getByRole("button", { name: "认识我的伙伴" }).click();
  const created = await creation;
  expect(created.status(), await created.text()).toBe(201);
  await expect(page.getByText("今日任务进度", { exact: true })).toBeVisible();
  await tasks(page);
  await expect(page.getByText("未记录 / 6,000")).toBeVisible();
  for (const [kcal, stage, xp] of [
    ["4999", "幼崽 · Lv.5", "4,999"],
    ["5000", "少年 · Lv.6", "5,000"],
    ["15000", "成年 · Lv.16", "15,000"],
  ]) {
    await records(page);
    await page.getByLabel("步数", { exact: true }).fill("8000");
    await page.getByLabel("活动卡路里 · kcal").fill(kcal);
    await page.getByLabel("睡眠时长 · 小时").fill("7");
    await page.getByRole("button", { name: "保存记录", exact: true }).click();
    await expect(
      page.getByRole("button", { name: "已保存", exact: true }),
    ).toBeVisible();
    await home(page);
    await expect(page.getByTestId("total-xp")).toHaveText(xp);
    await expect(page.getByText(stage)).toBeVisible();
  }
  await page.getByLabel("外观形象").selectOption("baby");
  await expect(
    page.getByRole("img", { name: "猫咪伙伴 · 幼崽形象" }),
  ).toBeVisible();
  await expect(page.getByText("成年 · Lv.16")).toBeVisible();
  await page.getByRole("button", { name: "抚摸 Lucky", exact: true }).click();
  await expect(page.getByText(/蹭了蹭你的手/)).toBeVisible();
  await tasks(page);
  for (const task of ["每日见面", "个人步数目标", "个人活动目标", "陪伴互动"]) {
    await page.getByRole("button", { name: `${task}奖励` }).click();
    await expect(page.getByRole("button", { name: `${task}奖励` })).toHaveText(
      "已领取",
    );
  }
  await expect(page.getByTestId("coin-balance")).toHaveText("90");
  expect(
    (await (await page.request.post("/api/tasks/daily_login/claim")).json())
      .balance,
  ).toBe(90);
  await page.getByLabel("每日步数目标").fill("7000");
  await page.getByRole("button", { name: "保存明日目标" }).click();
  await expect(page.getByText("新目标已保存，从明天开始生效。")).toBeVisible();
  await page.reload();
  await expect(page.getByTestId("total-xp")).toHaveText("15,000");
  await expect(page.getByTestId("coin-balance")).toHaveText("90");
  await expect(page.getByLabel("外观形象")).toHaveValue("baby");
  await page.screenshot({
    path: `${process.env.LUCKY_ARTIFACT_DIR || "../artifacts/phase3"}/home-desktop.png`,
    fullPage: true,
  });
  await records(page);
  await expect(page.getByLabel("活动卡路里 · kcal")).toHaveValue("15000");
  await page.getByRole("button", { name: "成就", exact: true }).click();
  await expect(page.getByText("成就图鉴", { exact: true })).toBeVisible();
  await page.screenshot({
    path: `${process.env.LUCKY_ARTIFACT_DIR || "../artifacts/phase3"}/achievements-desktop.png`,
    fullPage: true,
  });
  await page.getByRole("button", { name: "演示游乐场", exact: true }).click();
  await page.getByLabel("演示阶段").selectOption("adult");
  await page.getByLabel("演示伙伴").selectOption("dog");
  await page.getByRole("button", { name: "重置演示" }).click();
  await expect(page.getByText("成年 · Lv.17")).toBeVisible();
  await expect(
    page.getByRole("img", { name: "小狗伙伴 · 成年形象" }),
  ).toBeVisible();
  await expect(page.getByLabel("聊天内容")).toHaveCount(0);
  await page.getByRole("button", { name: "我的记录", exact: true }).click();
  await expect(page.getByTestId("total-xp")).toHaveText("15,000");
  await expect(page.getByTestId("coin-balance")).toHaveText("90");
  expect(errors).toEqual([]);
});
test("mobile: responsive tasks, rest state, input and model errors", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.request.patch("/api/settings/rest-day", {
    data: { rest_day: false },
  });
  await page.route("**/api/healthcheck", async (route) => {
    const r = await route.fetch();
    await route.fulfill({
      json: { ...(await r.json()), llm_configured: true },
    });
  });
  await page.goto("/");
  await tasks(page);
  await page.getByLabel("今天休息").check();
  await home(page);
  await expect(page.getByText("安心休息", { exact: true })).toBeVisible();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  await page.screenshot({
    path: `${process.env.LUCKY_ARTIFACT_DIR || "../artifacts/phase3"}/home-mobile.png`,
    fullPage: true,
  });
  expect(
    (
      await page.request.post("/api/health/daily", {
        data: { date: "2026-10-01", steps: -1 },
      })
    ).status(),
  ).toBe(422);
  await page.getByRole("button", { name: "Lucky 聊天", exact: true }).click();
  await page.route("**/api/chat", (route) =>
    route.fulfill({
      status: 502,
      json: {
        error: {
          code: "MODEL_UNAVAILABLE",
          message: "模型暂不可用（浏览器模拟失败）",
        },
      },
    }),
  );
  await page.getByLabel("聊天内容").fill("今天步数？");
  await page.getByRole("button", { name: "发送消息" }).click();
  await expect(page.getByText("模型暂不可用（浏览器模拟失败）")).toBeVisible();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
});
