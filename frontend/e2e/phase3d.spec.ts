import { test, expect } from "@playwright/test";
test("chat-only page keeps actual SQLite history after navigation and reload with fake provider", async ({
  page,
}) => {
  const status = await (await page.request.get("/api/healthcheck")).json();
  expect(status.model).toBe("fake-provider-browser");
  // Own fixture: do not depend on another test having saved health data.
  const seeded = await page.request.post("/api/health/daily", {
    data: { date: status.today, steps: 8000, active_kcal: 400, sleep_hours: 7,
      source: "manual", confirm_replace: true },
  });
  expect(seeded.status(), await seeded.text()).toBe(200);
  await page.goto("/");
  await expect(page.getByLabel("聊天内容")).toHaveCount(0);
  await expect(page.getByLabel("记录日期")).toHaveCount(0);
  await page.getByRole("button", { name: "Lucky 聊天", exact: true }).click();
  await page.getByLabel("聊天内容").fill("Lucky，我今天走了多少步？");
  await page.getByRole("button", { name: "发送消息" }).click();
  await expect(page.locator(".bubble.assistant")).toContainText("8000步");
  await expect(page.getByText("已查询本地记录")).toBeVisible();
  await page.getByRole("button", { name: "我的伙伴", exact: true }).click();
  await expect(page.getByLabel("聊天内容")).not.toBeVisible();
  await expect(page.locator(".bubble.assistant")).not.toBeVisible();
  await page.getByRole("button", { name: "Lucky 聊天", exact: true }).click();
  await expect(page.locator(".bubble.assistant")).toContainText("8000步");
  await page.reload();
  await page.getByRole("button", { name: "Lucky 聊天", exact: true }).click();
  await expect(page.locator(".bubble.assistant")).toContainText("8000步");
  await page.screenshot({
    path: `${process.env.LUCKY_ARTIFACT_DIR || "../artifacts/phase3"}/chat-desktop.png`,
    fullPage: true,
  });
});
