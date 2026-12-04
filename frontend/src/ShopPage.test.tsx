import {
  render,
  screen,
  fireEvent,
  waitFor,
  within,
} from "@testing-library/react";
import { beforeEach, test, expect, vi } from "vitest";
import ShopPage, { type Shop } from "./ShopPage";
let shop: Shop;
beforeEach(() => {
  sessionStorage.clear();
  vi.restoreAllMocks();
  shop = {
    scope: "demo",
    is_demo: true,
    balance: 40,
    products: [
      {
        item_id: "snack_fish",
        name: "小鱼干",
        category: "food",
        price: 20,
        description: "零食收藏",
        icon: "fish",
        repeatable: true,
        city_id: null,
        unlocked: true,
        owned: 0,
        purchasable: true,
      },
      {
        item_id: "postcard",
        name: "洛阳明信片",
        category: "souvenir",
        price: 100,
        description: "城市收藏",
        icon: "postcard",
        repeatable: false,
        city_id: "luoyang",
        unlocked: false,
        owned: 0,
        purchasable: false,
      },
    ],
    inventory: [],
    purchases: [],
  };
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => ({ ok: true, json: async () => shop })),
  );
});
test("buy requires confirmation and retries the same key after network failure", async () => {
  render(<ShopPage scope="demo" />);
  await screen.findByText("小鱼干");
  fireEvent.click(screen.getByRole("button", { name: "购买小鱼干" }));
  expect(fetch).toHaveBeenCalledTimes(1);
  const dialog = screen.getByRole("dialog");
  vi.mocked(fetch).mockRejectedValueOnce(new Error("offline"));
  fireEvent.click(within(dialog).getByRole("button", { name: "确认购买" }));
  await within(dialog).findByRole("alert");
  const body = vi.mocked(fetch).mock.calls[1][1]?.body;
  expect(JSON.parse(String(body))).not.toHaveProperty("price");
  shop.balance = 20;
  shop.inventory = [
    { item_id: "snack_fish", quantity: 1, acquired_at: "2026-10-15" },
  ];
  vi.mocked(fetch).mockResolvedValueOnce({
    ok: true,
    json: async () => ({ shop, replayed: true, purchase_id: "x" }),
  } as Response);
  fireEvent.click(within(dialog).getByRole("button", { name: "确认购买" }));
  await screen.findByText("这次购买已经成功，未重复扣币。");
  expect(vi.mocked(fetch).mock.calls[2][1]?.body).toEqual(body);
  expect(screen.getByTestId("shop-balance")).toHaveTextContent("20");
  fireEvent.click(screen.getByRole("button", { name: "我的背包" }));
  expect(screen.getByText("数量 1")).toBeInTheDocument();
});
test("city locks and category filter are visible", async () => {
  render(<ShopPage scope="demo" />);
  await screen.findByText("小鱼干");
  expect(screen.getByRole("button", { name: "购买洛阳明信片" })).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: "城市纪念品" }));
  expect(
    screen.queryByRole("button", { name: "购买小鱼干" }),
  ).not.toBeInTheDocument();
});
test("cancel never sends a purchase", async () => {
  render(<ShopPage scope="demo" />);
  await screen.findByText("小鱼干");
  fireEvent.click(screen.getByRole("button", { name: "购买小鱼干" }));
  fireEvent.click(screen.getByRole("button", { name: "取消" }));
  expect(fetch).toHaveBeenCalledTimes(1);
  expect(sessionStorage.getItem("lucky.purchase.demo")).toBeNull();
});
