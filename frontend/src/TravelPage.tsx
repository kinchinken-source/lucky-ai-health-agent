import { useEffect, useRef, useState, type FormEvent } from "react";
import { PixelIcon } from "./ValleyUI";
import { api } from "./api";
export type City = {
  id: string;
  name: string;
  province: string;
  badge: string;
  description: string;
  source_title: string;
  source_url: string;
  reviewed_on: string;
  unlocked?: boolean;
  unlocked_at?: string | null;
};
export type Route = {
  id: string;
  name: string;
  origin: City;
  stops: City[];
  steps_per_waypoint: number;
  city_reward: number;
  destination_reward: number;
};
export type Trip = {
  id: string;
  route: Route;
  started_at: string;
  start_day: string;
  timezone: string;
  start_steps: number | null;
  status: "active" | "completed";
  eligible_steps: number;
  completed_nodes: number;
  completed_at: string | null;
  current_node: string | null;
  node_progress: number;
  total_target: number;
};
export type Travel = {
  scope: string;
  is_demo: boolean;
  unlocked: boolean;
  balance: number;
  today: string;
  today_steps: number | null;
  routes: Route[];
  current: Trip | null;
  cities: City[];
  history: Trip[];
  events: {
    id: number;
    trip_id: string;
    kind: string;
    city_id: string;
    created_at: string;
    reward: number;
  }[];
  diary: { available: boolean; message: string };
};
function RouteArt() {
  return (
    <svg viewBox="0 0 175 48" className="route-art" preserveAspectRatio="xMidYMid slice" shapeRendering="crispEdges" aria-hidden="true">
      <path fill="#bddee2" d="M0 0h175v48H0z" />
      <path fill="#fae8b6" d="M139 4h8v2h2v7h-2v2h-8v-2h-2V6h2zM15 12h4V9h9v3h4v3H15zM101 10h5V7h7v3h4v3h-16z" />
      <path fill="#72948b" d="M0 30h13v-3h8v-3h6v-5h5v-4h5v5h6v5h10v5h14v-4h9v-5h6v-4h7v-4h6v5h6v5h8v4h12v3h17v-4h8v-4h7v-4h6v3h7v4h9v23H0z" />
      <path fill="#98a96c" d="M0 34h15v-3h24v3h18v4h22v-5h16v-4h17v3h19v5h22v-3h22v14H0z" />
      <path fill="#589bad" d="M108 29h7v4h-5v3h-11v4h-7v8H79v-5h6v-5h9v-4h10v-3h4z" />
      <path fill="#f5d48c" d="M0 41h19v-2h28v3h20v2h38v-3h20v-4h13v-3h20v-2h17v4h-17v2h-19v3h-12v4h-20v3H65v-2H45v-3H19v2H0z" />
      {[[18, 27, "#397356"], [46, 33, "#496745"], [61, 36, "#496745"], [121, 26, "#397356"], [149, 24, "#496745"], [158, 30, "#397356"]].map(([x, y, color]) =>
        <g key={x} transform={`translate(${x} ${y})`}><path fill={String(color)} d="M3 0h2v2h2v3h2v3H0V5h2V2h1z" /><path fill="#81543c" d="M3 8h3v3H3z" /></g>
      )}
      {[[28, 34], [116, 32], [163, 25]].map(([x, y]) =>
        <g key={x} transform={`translate(${x} ${y})`}><path fill="#a5543f" d="M0 4h2V2h2V0h3v2h2v2h2v2H0z" /><path fill="#f5dda9" d="M2 6h7v5H2z" /><path fill="#80583d" d="M5 8h2v3H5z" /></g>
      )}
    </svg>
  );
}
export default function TravelPage({ scope }: { scope: "real" | "demo" }) {
  const [travel, setTravel] = useState<Travel | null>(null),
    [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false),
    [steps, setSteps] = useState("");
  const requestKey = `lucky.trip.${scope}`;
  const [pending, setPending] = useState<{
    route_id: string;
    request_id: string;
  } | null>(() => {
    try {
      const p = JSON.parse(sessionStorage.getItem(requestKey) || "null");
      return p &&
        typeof p.route_id === "string" &&
        typeof p.request_id === "string"
        ? p
        : null;
    } catch {
      return null;
    }
  });
  const dialog = useRef<HTMLDialogElement>(null);
  function update(t: Travel) {
    setTravel(t);
    setSteps(t.today_steps === null ? "" : String(t.today_steps));
  }
  useEffect(() => {
    let live = true;
    api<Travel>(`/travel?scope=${scope}`)
      .then((t) => {
        if (live) update(t);
      })
      .catch((e) => {
        if (live) setError(e.message);
      });
    return () => {
      live = false;
    };
  }, [scope]);
  useEffect(() => {
    if (pending && travel && dialog.current && !dialog.current.open)
      dialog.current.showModal();
  }, [pending, travel]);
  function choose(route: Route) {
    const p = { route_id: route.id, request_id: crypto.randomUUID() };
    setPending(p);
    sessionStorage.setItem(requestKey, JSON.stringify(p));
    setError("");
  }
  function cancel() {
    if (busy) return;
    dialog.current?.close();
    setPending(null);
    sessionStorage.removeItem(requestKey);
  }
  async function start() {
    if (!pending || busy) return;
    setBusy(true);
    setError("");
    try {
      const r = await api<{ travel: Travel; replayed: boolean }>(
        `/travel/trips?scope=${scope}`,
        { method: "POST", body: JSON.stringify(pending) },
      );
      update(r.travel);
      setNotice(
        r.replayed
          ? "这段旅程已经启程，未重复创建。"
          : "出发啦！起始步数快照已保存。",
      );
      dialog.current?.close();
      setPending(null);
      sessionStorage.removeItem(requestKey);
    } catch (e) {
      setError(e instanceof Error ? e.message : "暂时无法出发，请重试。");
    } finally {
      setBusy(false);
    }
  }
  async function simulate(e?: FormEvent, value?: number) {
    e?.preventDefault();
    setBusy(true);
    setError("");
    try {
      const t = await api<Travel>("/game/demo/steps", {
        method: "POST",
        body: JSON.stringify({ steps: value ?? Number(steps) }),
      });
      update(t);
      setNotice("演示今日步数已更新，旅行已重新结算；真实记录未改变。");
    } catch (e) {
      setError(e instanceof Error ? e.message : "无法更新演示步数。");
    } finally {
      setBusy(false);
    }
  }
  const current = travel?.current;
  const selected = travel?.routes.find((r) => r.id === pending?.route_id);
  return (
    <div className="travel-page" aria-label="城市旅行">
      <div className="shop-heading">
        <div>
          <h2>城市旅行</h2>
          <p>带着日常的小脚印，一起收集城市的故事。</p>
        </div>
        <div className="wallet">
          <PixelIcon name="coin" size={20} />
          {scope === "demo" ? "演示金币" : "金币余额"}
          <strong>{travel?.balance ?? "—"}</strong>
        </div>
      </div>
      <div className="travel-disclaimer">
        <PixelIcon name="map" size={20} />
        <span>
          这是虚拟城市旅行。游戏步数不等于城市间真实公里数，线路示意不是道路导航。
        </span>
      </div>
      {notice && (
        <p role="status" className="game-notice">
          {notice}
        </p>
      )}
      {error && !pending && (
        <div className="alert" role="alert">
          {error}
          <button
            onClick={() => {
              setError("");
              void api<Travel>(`/travel?scope=${scope}`)
                .then(update)
                .catch((e) => setError(e.message));
            }}
          >
            重新加载
          </button>
        </div>
      )}
      {!travel && !error && <p role="status">正在打开旅行手册…</p>}
      {travel && (
        <>
          {!travel.unlocked && (
            <section className="travel-lock card">
              <RouteArt />
              <PixelIcon name="map" size={32} />
              <h2>长大一点，再一起远行</h2>
              <p>
                曾达到累计 15,000 活动
                XP、永久解锁成年阶段后开放。现在可以看看城市故事，不必急着出发。
              </p>
            </section>
          )}
          {current && (
            <section className="trip-card card">
              <div className="section-title">
                <h2>正在旅行 · {current.route.name}</h2>
                <span>
                  已抵达 {current.completed_nodes} /{" "}
                  {current.route.stops.length} 站
                </span>
              </div>
              <RouteArt />
              <ol className="city-track">
                <li className="reached">
                  <PixelIcon name="map" size={20} />
                  <b>{current.route.origin.name}</b>
                  <small>出发地</small>
                </li>
                {current.route.stops.map((c, i) => (
                  <li
                    className={
                      i < current.completed_nodes
                        ? "reached"
                        : i === current.completed_nodes
                          ? "next"
                          : ""
                    }
                    key={c.id}
                  >
                    <PixelIcon name="star" size={20} />
                    <b>{c.name}</b>
                    <small>
                      {i < current.completed_nodes
                        ? "已抵达"
                        : i === current.completed_nodes
                          ? "下一站"
                          : "待抵达"}
                    </small>
                  </li>
                ))}
              </ol>
              <p>
                下一站 · {current.route.stops[current.completed_nodes]?.name}
              </p>
              <div className="xp">
                <span data-testid="travel-progress">
                  {current.node_progress.toLocaleString()} /{" "}
                  {current.route.steps_per_waypoint.toLocaleString()} 游戏步数
                </span>
                <span>
                  起算后有效累计 {current.eligible_steps.toLocaleString()}
                </span>
              </div>
              <progress
                aria-label="当前城市进度"
                value={current.node_progress}
                max={current.route.steps_per_waypoint}
              />
              <p className="muted">
                启程日 {current.start_day} · {current.timezone} · 起始快照
                {current.start_steps === null
                  ? "未知，该日不计入"
                  : ` ${current.start_steps.toLocaleString()} 步`}
                。历史修订会同步未完成节点进度；已解锁城市保留。
              </p>
            </section>
          )}
          {scope === "demo" && (
            <section className="card demo-controls">
              <h2>模拟旅行脚步</h2>
              <p>
                修改演示今天的总步数，可测试新增和历史修订效果。这里不会写入真实健康记录。
              </p>
              <form className="demo-steps" onSubmit={(e) => void simulate(e)}>
                <label>
                  演示今日步数
                  <input
                    required
                    type="number"
                    min="0"
                    max="1000000"
                    step="1"
                    value={steps}
                    onChange={(e) => setSteps(e.target.value)}
                  />
                </label>
                <button disabled={busy}>保存演示步数</button>
                <button
                  type="button"
                  disabled={
                    busy ||
                    !current ||
                    (travel.today_steps ?? 0) +
                      (current?.route.steps_per_waypoint ?? 0) >
                      1000000
                  }
                  onClick={() =>
                    void simulate(
                      undefined,
                      (travel.today_steps ?? 0) +
                        (current?.route.steps_per_waypoint ?? 0),
                    )
                  }
                >
                  增加一站演示步数
                </button>
              </form>
              <p className="muted">阶段与金币场景在「我的伙伴」里重置。</p>
            </section>
          )}
          <section>
            <div className="section-title">
              <h2>选择一段旅程</h2>
              <span>
                {current ? "完成当前行程后可再次启程" : "按自己的节奏，慢慢走"}
              </span>
            </div>
            <div className="routes-grid">
              {travel.routes.map((r) => (
                <article key={r.id} className="route-choice card">
                  <RouteArt />
                  <h3>{r.name}</h3>
                  <p>
                    {r.origin.name} → {r.stops.map((c) => c.name).join(" → ")}
                  </p>
                  <p className="muted">
                    {r.stops.length} 个抵达节点 · 每站{" "}
                    {r.steps_per_waypoint.toLocaleString()} 游戏步数
                  </p>
                  <small>
                    新城市徽章 +{r.city_reward} 金币 · 首次完成旅行额外 +
                    {r.destination_reward}
                  </small>
                  {travel.unlocked && !current && (
                    <button
                      className="primary"
                      disabled={busy || !!pending}
                      onClick={() => choose(r)}
                      aria-label={`选择${r.name}`}
                    >
                      选择这条路线 <PixelIcon name="map" size={16} />
                    </button>
                  )}
                </article>
              ))}
            </div>
          </section>
          <section className="card">
            <div className="section-title">
              <h2>城市图鉴</h2>
              <span>
                {travel.cities.filter((c) => c.unlocked).length} 城已抵达
              </span>
            </div>
            <div className="city-guide">
              {travel.cities.map((c) => (
                <article
                  className={c.unlocked ? "city-unlocked" : ""}
                  key={c.id}
                >
                  <span className="city-badge">
                    <PixelIcon name="map" size={22} />
                  </span>
                  <h3>
                    {c.name}
                    <small>{c.province}</small>
                  </h3>
                  <b>
                    {c.unlocked ? `已解锁 · ${c.badge}` : `${c.badge} · 待抵达`}
                  </b>
                  <p>{c.description}</p>
                  <a href={c.source_url} target="_blank" rel="noreferrer">
                    {c.source_title} ↗
                  </a>
                  <small>资料核对：{c.reviewed_on}</small>
                </article>
              ))}
            </div>
          </section>
          <section className="card">
            <h2>旅行手册</h2>
            {travel.history.length ? (
              <ul className="purchase-list">
                {travel.history.map((t) => (
                  <li key={t.id}>
                    <span>
                      {t.route.name}
                      <small>
                        {t.start_day} 启程 · {t.completed_nodes} 站 · 已完成
                      </small>
                    </span>
                    <PixelIcon name="star" size={18} />
                  </li>
                ))}
              </ul>
            ) : (
              <p>还没有完成的旅行。新的故事，从第一次出发开始。</p>
            )}
            {travel.events.length > 0 && (
              <details>
                <summary>旅行事件 · 最近 100 条</summary>
                <ul className="purchase-list">
                  {travel.events.map((e) => (
                    <li key={e.id}>
                      <span>
                        {e.kind === "started"
                          ? "出发"
                          : e.kind === "completed"
                            ? "行程完成"
                            : "抵达城市"}{" "}
                        ·{" "}
                        {travel.cities.find((c) => c.id === e.city_id)?.name ||
                          e.city_id}
                        <small>
                          {new Date(e.created_at).toLocaleString("zh-CN")}
                        </small>
                      </span>
                      <b>{e.reward ? `+${e.reward} 金币` : "已记录"}</b>
                    </li>
                  ))}
                </ul>
              </details>
            )}
            <p className="muted">{travel.diary.message}</p>
          </section>
        </>
      )}
      <dialog
        ref={dialog}
        aria-labelledby="trip-title"
        className="purchase-dialog"
        onCancel={(e) => {
          e.preventDefault();
          cancel();
        }}
      >
        <h2 id="trip-title">准备出发</h2>
        <p>
          {selected?.origin.name} →{" "}
          {selected?.stops.map((c) => c.name).join(" → ")}
        </p>
        <p>
          完成前不能取消或改线。
          {travel?.today_steps === null
            ? "今日步数未知，该日不计入，将从次日起结算。"
            : `会记录启程时的今日步数快照，只计之后新增部分。`}
        </p>
        <p className="muted">
          起点不发城市奖励，已有历史步数不预存为旅行进度。
        </p>
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <div className="dialog-actions">
          <button disabled={busy} onClick={cancel}>
            再想想
          </button>
          <button
            className="primary"
            disabled={busy || !selected}
            onClick={() => void start()}
          >
            {busy ? "正在启程…" : "确认启程"}
          </button>
        </div>
      </dialog>
    </div>
  );
}
