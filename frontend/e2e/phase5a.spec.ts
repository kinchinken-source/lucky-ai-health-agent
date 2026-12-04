import { test, expect } from "@playwright/test";
test("5A: approve, edit, historical version, delete, and persistence on mobile", async ({
  page,
}) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Lucky 聊天", exact: true }).click();
  await page.getByLabel("聊天内容").fill("请记住：我的活动偏好是散步");
  await page.getByRole("button", { name: "发送消息" }).click();
  await expect(page.locator(".bubble.assistant")).toBeVisible();
  await page.getByRole("button", { name: "记忆管理", exact: true }).click();
  const panel = page.getByRole("region", { name: "记忆管理" });
  await expect(panel.getByRole('article').getByText(/活动偏好 · 待确认/)).toBeVisible();
  await panel.getByRole("button", { name: "确认这条记忆" }).click();
  await expect(panel.getByText(/已确认/).first()).toBeVisible();
  await panel.getByRole("button", { name: "编辑活动偏好" }).click();
  await panel.getByLabel("记忆内容").fill("游泳");
  await panel.getByRole("button", { name: "确认保存记忆" }).click();
  await expect(panel.getByText("游泳", { exact: true })).toBeVisible();
  await panel.getByRole("checkbox").check();
  await expect(panel.getByText("散步", { exact: true })).toBeVisible();
  await page.reload();
  await page.getByRole("button", { name: "Lucky 聊天", exact: true }).click();
  await page.getByRole("button", { name: "记忆管理", exact: true }).click();
  await expect(panel.getByText("游泳", { exact: true })).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
  await page.screenshot({
    path: `${process.env.LUCKY_ARTIFACT_DIR || "../artifacts/phase5a"}/phase5a-memory-mobile.png`,
    fullPage: true,
  });
  await panel.getByRole("button", { name: "删除活动偏好" }).click();
  await panel.getByRole("button", { name: "确认删除", exact: true }).click();
  await expect(panel.getByText(/还没有记忆/)).toBeVisible();
  const all = await (
    await page.request.get("/api/memories?include_history=true")
  ).json();
  expect(all).toEqual([]);
});
