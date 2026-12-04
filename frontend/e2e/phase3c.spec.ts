import { test, expect } from "@playwright/test";
test("3C: adult trip snapshot, revisions, city rewards, souvenir and isolation", async ({
  page,
}) => {
  await page.goto("/");
  const realBefore = await (await page.request.get("/api/travel")).json();
  await page.getByRole("button", { name: "演示游乐场", exact: true }).click();
  await page.getByLabel("演示阶段").selectOption("baby");
  await page.getByRole("button", { name: "重置演示" }).click();
  await expect(page.getByText("幼崽 · Lv.1")).toBeVisible();
  await page.getByRole("button", { name: "旅行", exact: true }).click();
  await expect(page.getByText("长大一点，再一起远行")).toBeVisible();
  await expect(page.getByRole("button", { name: "选择古都慢游" })).toHaveCount(
    0,
  );
  await page.getByRole("button", { name: "我的伙伴", exact: true }).click();
  await page.getByLabel("演示阶段").selectOption("adult");
  await page.getByRole("button", { name: "重置演示" }).click();
  await expect(page.getByText("成年 · Lv.17")).toBeVisible();
  await page.getByRole("button", { name: "旅行", exact: true }).click();
  await page.getByRole("button", { name: "选择从中原到江城" }).click();
  await page.getByRole("button", { name: "确认启程", exact: true }).click();
  await expect(page.getByTestId("travel-progress")).toHaveText(
    "0 / 28,000 游戏步数",
  );
  await page
    .getByRole("button", { name: "增加一站演示步数", exact: true })
    .click();
  await expect(page.getByText("已抵达 1 / 2 站")).toBeVisible();
  await expect(page.getByText("已解锁 · 茶乡足迹")).toBeVisible();
  await page.getByLabel("演示今日步数").fill("6001");
  await page.getByRole("button", { name: "保存演示步数" }).click();
  await expect(page.getByTestId("travel-progress")).toHaveText(
    "0 / 28,000 游戏步数",
  );
  await expect(page.getByText("已解锁 · 茶乡足迹")).toBeVisible();
  await page.getByLabel("演示今日步数").fill("40000");
  await page.getByRole("button", { name: "保存演示步数" }).click();
  await expect(page.getByTestId("travel-progress")).toHaveText(
    "6,000 / 28,000 游戏步数",
  );
  await page.screenshot({
    path: `${process.env.LUCKY_ARTIFACT_DIR || "../artifacts/phase3"}/travel-desktop.png`,
    fullPage: true,
  });
  await page.getByLabel("演示今日步数").fill("62000");
  await page.getByRole("button", { name: "保存演示步数" }).click();
  await expect(page.getByText("已解锁 · 江城相遇")).toBeVisible();
  await expect(page.getByText(/2 站 · 已完成/)).toBeVisible();
  const completed = await (
    await page.request.get("/api/travel?scope=demo")
  ).json();
  expect(completed.history[0].completed_nodes).toBe(2);
  await page.getByRole("button", { name: "商城", exact: true }).click();
  await page.getByRole("button", { name: "城市纪念品", exact: true }).click();
  await page
    .getByRole("button", { name: "购买武汉明信片", exact: true })
    .click();
  await page.getByRole("button", { name: "确认购买", exact: true }).click();
  await expect(page.getByText("购买成功，物品已放进背包。")).toBeVisible();
  await page.getByRole("button", { name: "我的背包", exact: true }).click();
  await expect(page.getByText("数量 1", { exact: true })).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  await page.screenshot({
    path: `${process.env.LUCKY_ARTIFACT_DIR || "../artifacts/phase3"}/backpack-mobile.png`,
    fullPage: true,
  });
  await page.getByRole("button", { name: "旅行", exact: true }).click();
  await expect(page.getByText("已解锁 · 江城相遇")).toBeVisible();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  await page.screenshot({
    path: `${process.env.LUCKY_ARTIFACT_DIR || "../artifacts/phase3"}/travel-mobile.png`,
    fullPage: true,
  });
  const realAfter = await (await page.request.get("/api/travel")).json();
  expect(realAfter).toEqual(realBefore);
});
