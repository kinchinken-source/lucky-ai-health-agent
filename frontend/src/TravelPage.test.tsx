import { render, screen, fireEvent, within } from "@testing-library/react";
import { beforeEach, test, expect, vi } from "vitest";
import TravelPage, { type Travel, type City } from "./TravelPage";
let data: Travel;
beforeEach(() => {
  sessionStorage.clear();
  vi.restoreAllMocks();
  const city: City = {
    id: "luoyang",
    name: "洛阳",
    province: "河南",
    badge: "古都来信",
    description: "城市简介",
    source_title: "政府资料",
    source_url: "https://m.ly.gov.cn/mlly/",
    reviewed_on: "2026-10-15",
    unlocked: false,
  };
  data = {
    scope: "demo",
    is_demo: true,
    unlocked: false,
    balance: 0,
    today: "2026-10-15",
    today_steps: 6000,
    routes: [
      {
        id: "route",
        name: "古都慢游",
        origin: { ...city, id: "zhengzhou", name: "郑州" },
        stops: [city],
        steps_per_waypoint: 28000,
        city_reward: 20,
        destination_reward: 100,
      },
    ],
    current: null,
    cities: [city],
    history: [],
    events: [],
    diary: { available: false, message: "AI旅行日记暂未开放" },
  };
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => ({ ok: true, json: async () => data })),
  );
});
test("minor sees unlock requirement and no unavailable start button", async () => {
  render(<TravelPage scope="demo" />);
  await screen.findByText("长大一点，再一起远行");
  expect(
    screen.queryByRole("button", { name: "选择古都慢游" }),
  ).not.toBeInTheDocument();
  expect(screen.getByText(/游戏步数不等于/)).toBeInTheDocument();
});
test("adult confirms start and current trip replaces route buttons", async () => {
  data.unlocked = true;
  render(<TravelPage scope="demo" />);
  await screen.findByRole("button", { name: "选择古都慢游" });
  fireEvent.click(screen.getByRole("button", { name: "选择古都慢游" }));
  expect(fetch).toHaveBeenCalledTimes(1);
  data.current = {
    id: "trip",
    route: data.routes[0],
    started_at: "2026-10-15",
    start_day: "2026-10-15",
    timezone: "Asia/Shanghai",
    start_steps: 6000,
    status: "active",
    eligible_steps: 0,
    completed_nodes: 0,
    completed_at: null,
    current_node: "luoyang",
    node_progress: 0,
    total_target: 28000,
  };
  vi.mocked(fetch).mockResolvedValueOnce({
    ok: true,
    json: async () => ({ travel: data, replayed: false }),
  } as Response);
  fireEvent.click(
    within(screen.getByRole("dialog")).getByRole("button", {
      name: "确认启程",
    }),
  );
  await screen.findByText("正在旅行 · 古都慢游");
  expect(
    screen.queryByRole("button", { name: "选择古都慢游" }),
  ).not.toBeInTheDocument();
  expect(screen.getByTestId("travel-progress")).toHaveTextContent("0 / 28,000");
  expect(fetch).toHaveBeenLastCalledWith(
    "/api/travel/trips?scope=demo",
    expect.objectContaining({ method: "POST" }),
  );
});
test("real page never exposes simulation controls", async () => {
  render(<TravelPage scope="real" />);
  await screen.findByText("长大一点，再一起远行");
  expect(screen.queryByLabelText("演示今日步数")).not.toBeInTheDocument();
});
