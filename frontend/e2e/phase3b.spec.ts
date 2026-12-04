import { test, expect } from "@playwright/test";
test("3B: demo purchase confirmation, backpack persistence, city lock and insufficient funds", async ({
  page,
}) => {
  await page.goto("/");
  await page.getByRole("button", { name: "演示游乐场", exact: true }).click();
  await page.getByLabel("演示阶段").selectOption("adult");
  await page.getByLabel("演示金币").selectOption("standard");
  await page.getByRole("button", { name: "重置演示" }).click();
  await expect(page.getByTestId("coin-balance")).toHaveText("3000");
  await page.getByRole("button", { name: "商城", exact: true }).click();
  await expect(page.getByTestId("shop-balance")).toHaveText("3000");
  await page.getByRole("button", { name: "购买小鱼干", exact: true }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await expect(page.getByTestId("shop-balance")).toHaveText("3000");
  await page.getByRole("button", { name: "确认购买", exact: true }).click();
  await expect(page.getByTestId("shop-balance")).toHaveText("2980");
  await expect(
    page.getByRole("button", { name: "购买洛阳明信片", exact: true }),
  ).toBeDisabled();
  await page.screenshot({
    path: `${process.env.LUCKY_ARTIFACT_DIR || "../artifacts/phase3"}/shop-desktop.png`,
    fullPage: true,
  });
  await page.reload();
  await page.getByRole("button", { name: "演示游乐场", exact: true }).click();
  await page.getByRole("button", { name: "商城", exact: true }).click();
  await page.getByRole("button", { name: "我的背包", exact: true }).click();
  await expect(page.getByText("数量 1", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "我的伙伴", exact: true }).click();
  await page.getByLabel("演示金币").selectOption("empty");
  await page.getByRole("button", { name: "重置演示" }).click();
  await expect(page.getByTestId("coin-balance")).toHaveText("0");
  await page.getByRole("button", { name: "商城", exact: true }).click();
  await page.getByRole("button", { name: "购买宠物床", exact: true }).click();
  await page.getByRole("button", { name: "确认购买", exact: true }).click();
  await expect(page.getByRole("dialog").getByRole("alert")).toContainText(
    "金币不足",
  );
});
