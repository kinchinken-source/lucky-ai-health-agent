import { test, expect } from "@playwright/test";

test("R1b: chat returns unique run IDs, survives navigation, errors are traced", async ({ page, request }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Lucky 聊天", exact: true }).click();
  await page.getByLabel("聊天内容").fill("查询今天记录的步数");
  const pending = page.waitForResponse(r => r.url().endsWith("/api/chat") && r.request().method() === "POST");
  await page.getByRole("button", { name: "发送消息" }).click();
  const response = await pending;
  const data = await response.json();
  expect(response.status()).toBe(200);
  expect(response.headers()["x-lucky-run-id"]).toBe(data.run_id);
  expect(response.headers()["x-lucky-trace-status"]).toBe("ok");
  await expect(page.locator(".bubble.assistant")).toBeVisible();
  await page.reload();
  await page.getByRole("button", { name: "Lucky 聊天", exact: true }).click();
  await expect(page.locator(".bubble.assistant")).toBeVisible();
  const invalid = await request.post("/api/chat", { data: { message: "", conversation_id: "bad" } });
  expect(invalid.status()).toBe(422);
  expect(invalid.headers()["x-lucky-run-id"]).toBeTruthy();
  expect(invalid.headers()["x-lucky-run-id"]).not.toBe(data.run_id);
  await page.screenshot({ path: `${process.env.LUCKY_ARTIFACT_DIR}/harness-chat.png`, fullPage: true });
});
