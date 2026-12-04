import { useEffect, useState } from "react";
import { api } from "./api";

type Memory = {
  id: string;
  slot: string;
  content: string;
  label: string;
  status: "pending" | "active" | "superseded";
  version: number;
  source: string;
  updated_at: string;
  expires_at: string;
  expired: boolean;
  synthetic: boolean;
};
const slots = [
  ["diet", "饮食偏好"],
  ["activity", "活动偏好"],
  ["style", "回复风格"],
  ["routine", "作息偏好"],
  ["pet_event", "宠物故事"],
  ["travel_event", "旅行故事"],
  ["plan_preference", "计划偏好"],
  ["feedback_preference", "反馈偏好"],
];
export default function MemoryPanel() {
  const [items, setItems] = useState<Memory[]>([]);
  const [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const [slot, setSlot] = useState("diet"),
    [content, setContent] = useState("");
  const [edit, setEdit] = useState<Memory | null>(null),
    [remove, setRemove] = useState<Memory | null>(null);
  const [notice, setNotice] = useState("");
  const [history, setHistory] = useState(false);
  async function load() {
    setItems(
      await api<Memory[]>(`/memories${history ? "?include_history=true" : ""}`),
    );
  }
  useEffect(() => {
    setBusy(true);
    load()
      .catch(() => setError("记忆读取失败，请重试。"))
      .finally(() => setBusy(false));
  }, [history]);
  async function act(path: string, method: string, body?: unknown) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await api(path, {
        method,
        ...(body ? { body: JSON.stringify(body) } : {}),
      });
      await load();
      setEdit(null);
      setRemove(null);
      setContent("");
      setNotice("记忆已更新；后续回答会使用最新确认的信息。");
    } catch (e) {
      setError(e instanceof Error ? e.message : "记忆操作失败。");
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="memory-panel" aria-label="记忆管理">
      <h3>你决定 Lucky 记住什么</h3>
      <p>
        聊天提到的偏好先放入待确认列表，确认后才会长期使用。这里只保存偏好与故事，不修改健康记录、金币或旅行。
      </p>
      <p className="muted">
        删除会同时清除同类旧记忆并阻止自动恢复。旧聊天记录仍保留给你查看，但修改前的聊天与摘要不会再送入后续
        AI 上下文。手动新增同类偏好可重新启用。
      </p>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {notice && <p role="status">{notice}</p>}
      <label>
        <input
          type="checkbox"
          checked={history}
          onChange={(e) => setHistory(e.target.checked)}
        />
        显示历史版本（只在询问以前时使用）
      </label>
      <button
        disabled={busy}
        onClick={() => {
          setBusy(true);
          load()
            .catch(() => setError("读取失败"))
            .finally(() => setBusy(false));
        }}
      >
        刷新记忆
      </button>
      {!items.length && !busy && (
        <p>
          还没有记忆。可以直接添加，或在聊天中说“我的活动偏好是散步”，再来确认。
        </p>
      )}
      {items.map((m) => (
        <article key={m.id} className="memory-item">
          <strong>
            {m.label} ·{" "}
            {m.expired
              ? "已过期，不参与回答"
              : m.status === "pending"
                ? "待确认"
                : m.status === "superseded"
                  ? "历史版本"
                  : "已确认"}
            {m.synthetic ? " · synthetic" : ""}
          </strong>
          <p>{m.content}</p>
          <small>
            {m.source === "user_message" ? "来自你的聊天" : "你已确认或编辑"} ·
            有效期至 {m.expires_at.slice(0, 10)}
          </small>
          <div className="memory-actions">
            {m.status === "pending" && (
              <button
                disabled={busy || m.expired}
                onClick={() =>
                  void act(`/memories/${m.id}/approve`, "POST", {
                    version: m.version,
                  })
                }
              >
                确认这条记忆
              </button>
            )}
            {m.status !== "superseded" && (
              <button
                disabled={busy}
                onClick={() => {
                  setEdit(m);
                  setSlot(m.slot);
                  setContent(m.content);
                }}
              >
                编辑{m.label}
              </button>
            )}
            <button disabled={busy} onClick={() => setRemove(m)}>
              删除{m.label}
            </button>
          </div>
        </article>
      ))}
      {remove && (
        <div role="group" aria-label="确认删除记忆" className="memory-item">
          <p>确认忘记“{remove.label}”？同类旧版本和候选也会清除。</p>
          <button
            disabled={busy}
            onClick={() =>
              void act(
                `/memories/${remove.id}?version=${remove.version}`,
                "DELETE",
              )
            }
          >
            确认删除
          </button>
          <button disabled={busy} onClick={() => setRemove(null)}>
            取消删除
          </button>
        </div>
      )}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void act(
            edit ? `/memories/${edit.id}` : "/memories",
            edit ? "PATCH" : "POST",
            edit ? { content, version: edit.version } : { slot, content },
          );
        }}
      >
        <h4>{edit ? "修改记忆" : "手动添加或替换记忆"}</h4>
        <label>
          记忆类型
          <select
            value={slot}
            disabled={busy || !!edit}
            onChange={(e) => setSlot(e.target.value)}
          >
            {slots.map(([s, label]) => (
              <option key={s} value={s}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label>
          记忆内容
          <input
            value={content}
            maxLength={160}
            required
            onChange={(e) => setContent(e.target.value)}
            placeholder="例如：散步"
          />
        </label>
        <p className="muted">
          同一类型只保留一条当前记忆；修改会保留历史版本，仅询问以前时使用。保存表示你确认替换。偏好有效180天，故事365天。
        </p>
        <button disabled={busy || !content.trim()} type="submit">
          {busy ? "正在保存…" : "确认保存记忆"}
        </button>
        {edit && (
          <button
            type="button"
            onClick={() => {
              setEdit(null);
              setContent("");
            }}
          >
            取消编辑
          </button>
        )}
      </form>
    </section>
  );
}
