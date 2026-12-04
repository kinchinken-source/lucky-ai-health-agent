import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import MemoryPanel from "./MemoryPanel";
import { api } from "./api";
vi.mock("./api", () => ({ api: vi.fn() }));
afterEach(() => vi.resetAllMocks());
const item = {
  id: "m",
  slot: "activity",
  label: "活动偏好",
  content: "散步",
  status: "pending",
  version: 1,
  expires_at: "2027-01-01",
  source: "user_message",
};
test("candidate requires approval and deletion requires confirmation", async () => {
  vi.mocked(api).mockResolvedValue([item]);
  render(<MemoryPanel />);
  fireEvent.click(await screen.findByText("确认这条记忆"));
  await waitFor(() =>
    expect(api).toHaveBeenCalledWith(
      "/memories/m/approve",
      expect.objectContaining({ method: "POST", body: '{"version":1}' }),
    ),
  );
  await waitFor(() =>
    expect(screen.getByText("删除活动偏好")).not.toBeDisabled(),
  );
  fireEvent.click(screen.getByText("删除活动偏好"));
  expect(api).not.toHaveBeenCalledWith(
    expect.stringContaining("?version="),
    expect.anything(),
  );
  vi.mocked(api).mockResolvedValue([]);
  fireEvent.click(screen.getByText("确认删除"));
  await waitFor(() =>
    expect(api).toHaveBeenCalledWith("/memories/m?version=1", {
      method: "DELETE",
    }),
  );
});
test("manual save and edit use current version; failures are visible", async () => {
  vi.mocked(api).mockResolvedValue([item]);
  render(<MemoryPanel />);
  fireEvent.click(await screen.findByText("编辑活动偏好"));
  fireEvent.change(screen.getByLabelText("记忆内容"), {
    target: { value: "游泳" },
  });
  vi.mocked(api).mockRejectedValueOnce(new Error("记忆已变化，请刷新"));
  fireEvent.click(screen.getByText("确认保存记忆"));
  expect(await screen.findByRole("alert")).toHaveTextContent("记忆已变化");
  expect(api).toHaveBeenCalledWith(
    "/memories/m",
    expect.objectContaining({
      method: "PATCH",
      body: '{"content":"游泳","version":1}',
    }),
  );
});
test("empty and expired states do not imply usable memory", async () => {
  vi.mocked(api).mockResolvedValue([{ ...item, expired: true }]);
  render(<MemoryPanel />);
  expect(await screen.findByText(/已过期，不参与回答/)).toBeInTheDocument();
  expect(screen.getByText("确认这条记忆")).toBeDisabled();
});
