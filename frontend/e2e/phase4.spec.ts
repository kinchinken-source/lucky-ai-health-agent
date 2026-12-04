import { test, expect } from "@playwright/test";
test("4: actual BGE/Chroma/reranker citations persist through navigation and refresh", async ({
  page,
  request,
}) => {
  const status = await request.get("/api/knowledge/status");
  expect((await status.json()).index_ready).toBe(true);
  await page.goto("/");
  await page.getByRole("button", { name: "Lucky 聊天", exact: true }).click();
  await page
    .getByRole("textbox", { name: "聊天内容" })
    .fill("请查询资料：一般成年人的睡眠时长与睡眠质量是什么关系？");
  await page.getByRole("button", { name: "发送消息" }).click();
  await expect(page.locator(".sources").last()).toBeVisible({ timeout: 45000 });
  await expect(page.locator(".used-tools").last()).toContainText(
    "健康知识检索 · 已查询",
  );
  const source = page.locator(".sources").last().getByRole("link").first();
  await expect(source).toHaveAttribute(
    "href",
    /^https:\/\/www\.(cdc\.gov|who\.int)\//,
  );
  await page.getByRole("button", { name: "我的伙伴", exact: true }).click();
  await expect(page.locator(".chat-card")).not.toBeVisible();
  await page.getByRole("button", { name: "Lucky 聊天", exact: true }).click();
  await expect(page.locator(".sources").last()).toBeVisible();
  await page.reload();
  await page.getByRole("button", { name: "Lucky 聊天", exact: true }).click();
  await expect(page.locator(".sources").last()).toBeVisible();
  await page.screenshot({
    path: `${process.env.LUCKY_ARTIFACT_DIR || "../artifacts/phase4"}/phase4-chat-sources-desktop.png`,
    fullPage: true,
  });
  await page.setViewportSize({ width: 390, height: 844 });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
  await page.screenshot({
    path: `${process.env.LUCKY_ARTIFACT_DIR || "../artifacts/phase4"}/phase4-chat-sources-mobile.png`,
    fullPage: true,
  });
});
test("4: insufficient evidence has no fabricated sources and model failure stays actionable", async ({
  page,
}) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Lucky 聊天", exact: true }).click();
  await page.getByRole("textbox", { name: "聊天内容" }).fill("请查询火星天气");
  await page.getByRole("button", { name: "发送消息" }).click();
  await expect(page.locator(".evidence-note").last()).toContainText(
    "证据不足",
    { timeout: 45000 },
  );
  await expect(
    page.locator(".bubble.assistant").last().locator(".sources"),
  ).toHaveCount(0);
  await page.route("**/api/chat", (route) =>
    route.fulfill({
      status: 503,
      contentType: "application/json",
      body: JSON.stringify({
        error: {
          code: "MODEL_UNAVAILABLE",
          message: "模型暂不可用，请稍后再试。",
        },
      }),
    }),
  );
  await page.getByRole("textbox", { name: "聊天内容" }).fill("再问一次");
  await page.getByRole("button", { name: "发送消息" }).click();
  await expect(page.getByRole("alert")).toContainText("模型暂不可用");
});
