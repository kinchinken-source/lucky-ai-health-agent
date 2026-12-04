import { test, expect } from "@playwright/test";
import { writeFileSync } from "node:fs";

test("desktop: real SQLite persistence, live DeepSeek tool calling and saved conversation", async ({
  page,
}) => {
  test.skip(
    process.env.LUCKY_LIVE_TEST !== "1",
    "Explicit opt-in required: one live LLM question; no retries.",
  );
  await page.goto("/");
  await expect(page.getByText("遇见你的新伙伴")).toBeVisible();
  await page.getByLabel("宠物名字").fill("Lucky");
  await page.getByRole("button", { name: "认识我的伙伴" }).click();
  await expect(page.getByText("嗨，我是 Lucky")).toBeVisible();
  await page.getByRole("button", { name: "健康与任务", exact: true }).click();
  await page.getByLabel("步数", { exact: true }).fill("8000");
  await page.getByLabel("活动卡路里 · kcal").fill("400");
  await page.getByLabel("睡眠时长 · 小时").fill("7");
  await page.getByLabel("这是演示数据").check();
  await page.getByRole("button", { name: "保存记录" }).click();
  await expect(page.getByRole("button", { name: "已保存" })).toBeVisible();
  await page.reload();
  await expect(page.getByText("嗨，我是 Lucky")).toBeVisible();
  await page.getByRole("button", { name: "健康与任务", exact: true }).click();
  await expect(page.getByLabel("步数", { exact: true })).toHaveValue("8000");
  await expect(page.getByLabel("活动卡路里 · kcal")).toHaveValue("400");
  await expect(page.getByLabel("睡眠时长 · 小时")).toHaveValue("7");
  await expect(page.getByLabel("这是演示数据")).toBeChecked();
  const today = (
    await (await page.request.get("/api/health/summary")).json()
  ).days.at(-1);
  expect(today.steps).toBe(8000);
  const started = Date.now();
  const responsePromise = page.waitForResponse(
    (r) => r.url().endsWith("/api/chat") && r.request().method() === "POST",
    { timeout: 110000 },
  );
  await page.getByRole("button", { name: "Lucky 聊天", exact: true }).click();
  await page.getByLabel("聊天内容").fill("Lucky，我今天走了多少步？");
  await page.getByRole("button", { name: "发送消息" }).click();
  const response = await responsePromise;
  const body = await response.json();
  writeFileSync(
    "../artifacts/live-llm-result.json",
    JSON.stringify(
      {
        date: new Date().toISOString(),
        test_questions: 1,
        model: process.env.DEEPSEEK_MODEL || "deepseek-flash",
        synthetic_data: true,
        http_status: response.status(),
        elapsed_ms: Date.now() - started,
        database_steps: today.steps,
        ...body,
        cost_note:
          "Provider returned token usage, not a billed amount; no price estimate asserted.",
      },
      null,
      2,
    ),
  );
  expect(response.status(), JSON.stringify(body)).toBe(200);
  expect(body.tools_used).toContainEqual({
    name: "get_today_health",
    status: "ok",
  });
  expect(body.reply).toMatch(/8[,.，]?000|八千/);
  expect(body.reply).toMatch(/演示|模拟/);
  await expect(page.getByText("已查询本地记录")).toBeVisible();
  await page.screenshot({
    path: `${process.env.LUCKY_ARTIFACT_DIR || "../artifacts"}/lucky-desktop.png`,
    fullPage: true,
  });
  await page.reload();
  await page.getByRole("button", { name: "Lucky 聊天", exact: true }).click();
  await expect(page.locator(".bubble.assistant")).toContainText(
    body.reply.replace(/\*\*/g, ""),
  );
  await page.getByRole("button", { name: "开始新对话" }).click();
  await expect(page.getByText("有些小事，可以和我说。")).toBeVisible();
});

test("mobile: responsive layout and model error feedback without live call", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.route("**/api/healthcheck", async (route) => {
    const r = await route.fetch();
    return route.fulfill({
      json: { ...(await r.json()), llm_configured: true },
    });
  });
  await page.goto("/");
  await expect(
    page.getByRole("heading", { name: "每一天，都有陪伴。" }),
  ).toBeVisible();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
  await page.getByRole("button", { name: "Lucky 聊天", exact: true }).click();
  await page.route("**/api/chat", (route) =>
    route.fulfill({
      status: 502,
      contentType: "application/json",
      body: JSON.stringify({
        error: {
          code: "MODEL_UNAVAILABLE",
          message: "AI 服务不可用（测试模拟），请稍后再试。",
        },
      }),
    }),
  );
  await page.getByLabel("聊天内容").fill("这是一条错误反馈测试，不访问模型。");
  await page.getByRole("button", { name: "发送消息" }).click();
  await expect(page.getByRole("alert")).toContainText("AI 服务不可用");
  await expect(page.getByLabel("聊天内容")).toHaveValue(
    "这是一条错误反馈测试，不访问模型。",
  );
  await page.screenshot({
    path: `${process.env.LUCKY_ARTIFACT_DIR || "../artifacts"}/lucky-mobile.png`,
    fullPage: true,
  });
});

test("persisted live result renders after reload without another LLM request", async ({
  page,
}) => {
  test.skip(
    process.env.LUCKY_REPLAY_TEST !== "1",
    "Optional replay of an existing synthetic live-test database",
  );
  const { readFileSync } = await import("node:fs");
  const prior = JSON.parse(
    readFileSync("../artifacts/live-llm-result.json", "utf8"),
  );
  test.skip(
    prior.http_status !== 200,
    "Requires a successful prior live test artifact",
  );
  await page.addInitScript(
    (id) => localStorage.setItem("lucky.conversation.v1", id),
    prior.conversation_id,
  );
  let llmCalls = 0;
  await page.route("**/api/chat", (route) => {
    llmCalls++;
    return route.abort();
  });
  await page.goto("/");
  await page.getByRole("button", { name: "健康与任务", exact: true }).click();
  await expect(page.getByLabel("步数", { exact: true })).toHaveValue("8000");
  await page.getByRole("button", { name: "Lucky 聊天", exact: true }).click();
  await expect(page.locator(".bubble.assistant")).toContainText("8000");
  await expect(page.locator(".bubble.assistant")).toContainText("演示");
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({
    path: `${process.env.LUCKY_ARTIFACT_DIR || "../artifacts"}/lucky-desktop.png`,
    fullPage: true,
  });
  await page.setViewportSize({ width: 390, height: 844 });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
  await page.screenshot({
    path: `${process.env.LUCKY_ARTIFACT_DIR || "../artifacts"}/lucky-mobile-home.png`,
    fullPage: true,
  });
  expect(llmCalls).toBe(0);
});
