import { test, expect } from "@playwright/test";
test("3A: navigation has five distinct bodies; home is a pet summary", async ({
  page,
}) => {
  await page.goto("/");
  await expect(page.getByTestId("page-home")).toBeVisible();
  await expect(page.getByLabel("聊天内容")).toHaveCount(0);
  await expect(page.getByLabel("记录日期")).toHaveCount(0);
  for (const [label, id] of [
    ["健康与任务", "health"],
    ["旅行", "travel"],
    ["商城", "shop"],
    ["Lucky 聊天", "chat"],
    ["我的伙伴", "home"],
  ]) {
    await page.getByRole("button", { name: label, exact: true }).click();
    await expect(page.getByTestId(`page-${id}`)).toBeVisible();
    await expect(page.locator(".page-body")).toHaveCount(1);
  }
  await page.setViewportSize({ width: 390, height: 844 });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  await expect(
    page.getByRole("button", { name: "旅行", exact: true }),
  ).toBeInViewport();
});
