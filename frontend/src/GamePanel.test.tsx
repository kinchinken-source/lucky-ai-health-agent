import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { beforeEach, expect, test, vi } from "vitest";
import GamePanel, { type Game } from "./GamePanel";
import PetArt from "./PetArt";
import fixture from "./game-fixture.json";
let state: Game;
beforeEach(() => {
  vi.restoreAllMocks();
  state = structuredClone(fixture) as Game;
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => ({ ok: true, json: async () => state })),
  );
});
const mount = () =>
  render(<GamePanel scope="real" refresh={0} fallbackPet={null} />);
test("unknown activity remains unknown and locked appearances cannot be chosen", async () => {
  mount();
  await screen.findByText("今日任务");
  expect(screen.getByText("未记录 / 6,000")).toBeInTheDocument();
  expect(
    screen.getByRole("button", { name: "个人步数目标奖励" }),
  ).toBeDisabled();
  expect(screen.getByRole("option", { name: "成年 · 未解锁" })).toBeDisabled();
  expect(screen.getAllByText("成长纪念徽章 · 无金币")).toHaveLength(2);
});
test("claim refreshes balance and prevents duplicate click", async () => {
  mount();
  await screen.findByText("今日任务");
  const next = structuredClone(state);
  next.balance = 5;
  next.daily_earned = 5;
  next.tasks[0].claimed = true;
  next.tasks[0].claimable = false;
  vi.mocked(fetch).mockResolvedValueOnce({
    ok: true,
    json: async () => next,
  } as Response);
  fireEvent.click(screen.getByRole("button", { name: "每日见面奖励" }));
  await screen.findByText("已领取 5 金币。");
  expect(screen.getByTestId("coin-balance")).toHaveTextContent("5");
  expect(screen.getByRole("button", { name: "每日见面奖励" })).toBeDisabled();
  expect(fetch).toHaveBeenLastCalledWith(
    "/api/tasks/daily_login/claim?scope=real",
    expect.objectContaining({ method: "POST" }),
  );
});
test("adult can wear baby appearance while staying adult", async () => {
  state.progression.stage = "adult";
  state.progression.xp_stage = "adult";
  state.progression.level = 16;
  state.progression.unlocked_stages = ["baby", "youth", "adult"];
  state.progression.appearance_stage = "baby";
  mount();
  await screen.findByText("成年 · Lv.16");
  expect(
    screen.getByRole("img", { name: "猫咪伙伴 · 幼崽形象" }),
  ).toBeInTheDocument();
  expect(screen.getByLabelText("外观形象")).toHaveValue("baby");
});
test("game request failure is visible and retryable", async () => {
  vi.mocked(fetch).mockRejectedValueOnce(new Error("offline"));
  mount();
  expect(await screen.findByRole("alert")).toHaveTextContent("连接中断");
  fireEvent.click(screen.getByText("重试加载"));
  await screen.findByText("今日任务");
});
test("demo mutations always have explicit demo scope", async () => {
  state.scope = "demo";
  state.is_demo = true;
  render(<GamePanel scope="demo" refresh={0} fallbackPet={null} />);
  await screen.findByText("今日任务");
  fireEvent.click(screen.getByRole("button", { name: "抚摸 米米" }));
  await waitFor(() =>
    expect(fetch).toHaveBeenLastCalledWith(
      "/api/pets/interact?scope=demo",
      expect.objectContaining({ method: "POST" }),
    ),
  );
  await screen.findByText(/蹭了蹭你的手/);
});
test("all six SVG variants expose their species and selected stage", () => {
  const { rerender } = render(<PetArt species="cat" stage="baby" />);
  for (const species of ["cat", "dog"] as const)
    for (const stage of ["baby", "youth", "adult"] as const) {
      rerender(<PetArt species={species} stage={stage} />);
      expect(screen.getByRole("img")).toHaveAttribute(
        "aria-label",
        `${species === "cat" ? "猫咪" : "小狗"}伙伴 · ${{ baby: "幼崽", youth: "少年", adult: "成年" }[stage]}形象`,
      );
    }
});

test("rest switch responds immediately and rolls back on failed save", async () => {
  mount();
  await screen.findByText("今日任务");
  let fail!: (reason: Error) => void;
  vi.mocked(fetch).mockImplementationOnce(
    () =>
      new Promise((_resolve, reject) => {
        fail = reject;
      }),
  );
  const checkbox = screen.getByLabelText("今天休息");
  fireEvent.click(checkbox);
  expect(checkbox).toBeChecked();
  expect(checkbox).toBeDisabled();
  fail(new Error("offline"));
  await screen.findByRole("alert");
  expect(checkbox).not.toBeChecked();
  expect(checkbox).not.toBeDisabled();
});
