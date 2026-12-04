import { render, screen, waitFor, fireEvent } from "@testing-library/react";
import { beforeEach, vi, expect, test } from "vitest";
import App from "./App";
import gameFixture from "./game-fixture.json";
import { api, showValue } from "./api";
const empty = {
  date: "2026-10-14",
  steps: null,
  active_kcal: null,
  sleep_hours: null,
  source: null,
  is_demo: false,
  recorded: false,
};
beforeEach(() => {
  localStorage.clear();
  vi.restoreAllMocks();
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => ({
      ok: true,
      json: async () =>
        url.includes("/game/")
          ? gameFixture
          : url.endsWith("current")
            ? { pet: null }
            : url.endsWith("summary")
              ? {
                  today: "2026-10-14",
                  timezone: "Asia/Shanghai",
                  days: [empty],
                }
              : { llm_configured: false },
    })),
  );
});
test("missing values remain unknown while zero is displayed", () => {
  expect(showValue(null)).toBe("未记录");
  expect(showValue(0)).toBe("0");
});
test("renders empty pet and health states and unconfigured model", async () => {
  render(<App />);
  await screen.findByText("遇见你的新伙伴");
  expect(screen.getAllByText("未记录").length).toBeGreaterThan(2);
  fireEvent.click(screen.getByRole("button", { name: "Lucky 聊天" }));
  expect(
    screen.getByText("AI 尚未配置，宠物和健康记录仍可使用。"),
  ).toBeInTheDocument();
  expect(screen.getByLabelText("发送消息")).toBeDisabled();
});
test("backend connection failure is visible and retryable", async () => {
  vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("offline")));
  render(<App />);
  expect(await screen.findByRole("alert")).toHaveTextContent("连接中断");
  expect(screen.getByText("重新连接")).toBeInTheDocument();
});
test("pet creation sends selected species and name", async () => {
  const fetcher = vi.mocked(fetch);
  render(<App />);
  await screen.findByText("遇见你的新伙伴");
  fetcher.mockImplementationOnce(
    async () =>
      ({
        ok: true,
        json: async () => ({
          pet: {
            id: 1,
            name: "米米",
            species: "cat",
            level: 1,
            total_xp: 0,
            stage: "baby",
            mood: "期待陪伴",
          },
        }),
      }) as Response,
  );
  fireEvent.click(screen.getByRole("button", { name: "猫咪" }));
  fireEvent.change(screen.getByLabelText("宠物名字"), {
    target: { value: "米米" },
  });
  fireEvent.click(screen.getByText("认识我的伙伴"));
  expect(await screen.findByText("嗨，我是 米米")).toBeInTheDocument();
  await waitFor(() =>
    expect(fetcher).toHaveBeenCalledWith(
      "/api/pets",
      expect.objectContaining({
        body: JSON.stringify({ name: "米米", species: "cat" }),
      }),
    ),
  );
});
test("API errors retain safe backend message", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue({
      ok: false,
      status: 502,
      json: async () => ({
        error: { code: "MODEL_UNAVAILABLE", message: "AI 服务不可用" },
      }),
    }),
  );
  await expect(api("/chat")).rejects.toMatchObject({
    code: "MODEL_UNAVAILABLE",
    message: "AI 服务不可用",
  });
});

test("navigation switches bodies and home never duplicates full chat or health editor", async () => {
  render(<App />);
  await screen.findByText("遇见你的新伙伴");
  expect(screen.queryByLabelText("聊天内容")).not.toBeInTheDocument();
  expect(screen.queryByLabelText("记录日期")).not.toBeInTheDocument();
  for (const [label, id] of [
    ["健康与任务", "health"],
    ["旅行", "travel"],
    ["商城", "shop"],
    ["Lucky 聊天", "chat"],
    ["我的伙伴", "home"],
  ]) {
    fireEvent.click(screen.getByRole("button", { name: label }));
    expect(screen.getByTestId(`page-${id}`)).toBeInTheDocument();
    expect(document.querySelectorAll(".page-body")).toHaveLength(1);
  }
});

test("saved conversation survives switching pages", async () => {
  localStorage.setItem(
    "lucky.conversation.v1",
    "123e4567-e89b-42d3-a456-426614174000",
  );
  const original = vi.mocked(fetch).getMockImplementation()!;
  vi.mocked(fetch).mockImplementation(async (url, options) =>
    String(url).includes("/chat/history")
      ? ({
          ok: true,
          json: async () => ({
            messages: [{ role: "assistant", content: "原来的对话还在。" }],
          }),
        } as Response)
      : original(url, options),
  );
  render(<App />);
  await screen.findByText("遇见你的新伙伴");
  for (let i = 0; i < 2; i++) {
    fireEvent.click(screen.getByRole("button", { name: "Lucky 聊天" }));
    await screen.findByText("原来的对话还在。");
    fireEvent.click(screen.getByRole("button", { name: "我的伙伴" }));
    expect(screen.getByLabelText("聊天内容")).not.toBeVisible();
  }
});

test("an in-flight chat stays alive while its page is hidden", async () => {
  let finish!: (response: Response) => void;
  const cid = "123e4567-e89b-42d3-a456-426614174000";
  const original = vi.mocked(fetch).getMockImplementation()!;
  vi.mocked(fetch).mockImplementation(async (url, options) => {
    if (String(url).endsWith("healthcheck"))
      return {
        ok: true,
        json: async () => ({ llm_configured: true }),
      } as Response;
    if (String(url).includes("/chat/history"))
      return {
        ok: true,
        json: async () => ({
          messages: [{ role: "assistant", content: "查询完成，8000步。" }],
        }),
      } as Response;
    if (String(url).endsWith("/chat"))
      return new Promise((resolve) => {
        finish = resolve;
      });
    return original(url, options);
  });
  render(<App />);
  await screen.findByText("遇见你的新伙伴");
  fireEvent.click(screen.getByRole("button", { name: "Lucky 聊天" }));
  fireEvent.change(screen.getByLabelText("聊天内容"), {
    target: { value: "今天步数？" },
  });
  fireEvent.click(screen.getByLabelText("发送消息"));
  fireEvent.click(screen.getByRole("button", { name: "我的伙伴" }));
  expect(screen.getByLabelText("聊天内容")).not.toBeVisible();
  finish({
    ok: true,
    json: async () => ({
      conversation_id: cid,
      reply: "查询完成，8000步。",
      tools_used: [{ name: "get_today_health", status: "ok" }],
    }),
  } as Response);
  await waitFor(() =>
    expect(localStorage.getItem("lucky.conversation.v1")).toBe(cid),
  );
  fireEvent.click(screen.getByRole("button", { name: "Lucky 聊天" }));
  expect(await screen.findByText("查询完成，8000步。")).toBeVisible();
});
