import { useEffect, useState, type FormEvent } from "react";
import { PixelIcon, ValleyClouds, WoodTag } from "./ValleyUI";
import { api, type Pet } from "./api";
import PetArt, { ValleyPet, type PetCue } from "./PetArt";
export type Stage = "baby" | "youth" | "adult";
export const stageNames = { baby: "幼崽", youth: "少年", adult: "成年" };
export type Game = {
  scope: "real" | "demo";
  is_demo: boolean;
  date: string;
  timezone: string;
  pet: Pet | null;
  progression: {
    level: number;
    total_xp: number;
    stage: Stage;
    xp_stage: Stage;
    appearance_stage: Stage;
    unlocked_stages: Stage[];
    progress_in_level: number;
    level_cost: number;
    xp_to_next_level: number;
    next_unlock: string;
  };
  balance: number;
  daily_earned: number;
  daily_max: number;
  closeness: number;
  mood: string;
  vitality: string;
  rest_day: boolean;
  goals: {
    steps: number;
    active_kcal: number;
    pending: {
      steps: number;
      active_kcal: number;
      effective_date: string;
    } | null;
  };
  tasks: {
    id: string;
    name: string;
    reward: number;
    claimed: boolean;
    claimable: boolean;
    paused: boolean;
    current: number | null;
    target: number | null;
  }[];
  achievements: {
    id: string;
    name: string;
    current: number;
    threshold: number;
    reward: number;
    unlocked: boolean;
    badge: string;
  }[];
  ledger: {
    id: number;
    amount: number;
    event_type: string;
    reference_id: string;
    created_at: string;
    balance_after: number;
  }[];
};
const message = (e: unknown) =>
  e instanceof Error ? e.message : "暂时无法完成，请重试。";
export default function GamePanel({
  scope,
  refresh,
  view = "all",
  fallbackPet,
  onChange,
}: {
  scope: "real" | "demo";
  refresh: number;
  view?: string;
  fallbackPet: Pet | null;
  onChange?: (game: Game) => void;
}) {
  const [game, setGame] = useState<Game | null>(null);
  const [cue, setCue] = useState<PetCue | null>(null);
  const [busy, setBusy] = useState(false),
    [loading, setLoading] = useState(true);
  const [error, setError] = useState(""),
    [notice, setNotice] = useState("");
  const [steps, setSteps] = useState(""),
    [kcal, setKcal] = useState("");
  const [funds, setFunds] = useState("standard");
  const [demoStage, setDemoStage] = useState<Stage>("adult"),
    [species, setSpecies] = useState<"cat" | "dog">("cat");
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError("");
    api<Game>(`/game/check-in?scope=${scope}`, {
      method: "POST",
      signal: controller.signal,
    })
      .then((g) => {
        if (!controller.signal.aborted) {
          setGame(g);
          onChange?.(g);
          setSteps(String(g.goals.pending?.steps ?? g.goals.steps));
          setKcal(String(g.goals.pending?.active_kcal ?? g.goals.active_kcal));
        }
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError(message(e));
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [scope, refresh]);
  async function act(
    path: string,
    body: unknown = {},
    method = "POST",
    success = "已保存",
  ) {
    const previous = game;
    if (path === "/settings/rest-day" && game) {
      setGame({ ...game, rest_day: (body as { rest_day: boolean }).rest_day });
    }
    setBusy(true);
    setError("");
    setNotice("");
    setCue(null);
    try {
      const g = await api<Game>(
        `${path}${path.includes("/demo/reset") ? "" : `?scope=${scope}`}`,
        { method, body: JSON.stringify(body) },
      );
      if (path === "/game/demo/reset") {
        sessionStorage.removeItem("lucky.purchase.demo");
        sessionStorage.removeItem("lucky.trip.demo");
      }
      setGame(g);
      onChange?.(g);
      setNotice(success);
      if (path === "/pets/interact") setCue({ pose: "happy" });
      if (path.endsWith("/claim")) setCue({ pose: "reward" });
    } catch (e) {
      if (path === "/settings/rest-day") setGame(previous);
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }
  const pet = game?.pet ?? fallbackPet;
  function saveGoals(e: FormEvent) {
    e.preventDefault();
    void act(
      "/settings/goals",
      { steps: Number(steps), active_kcal: Number(kcal) },
      "PATCH",
      "新目标已保存，从明天开始生效。",
    );
  }
  return (
    <div
      className={view === "home" ? "game-panel valley-game-home" : "game-panel"}
      aria-label={scope === "demo" ? "演示游乐场" : "成长与任务"}
    >
      {error && (
        <div role="alert" className="alert">
          {error}
          <button disabled={busy} onClick={() => void act("/game/check-in")}>
            重试加载
          </button>
        </div>
      )}
      {notice && (
        <p className="game-notice" role="status">
          {cue?.pose === "reward" && view !== "home" && <PetArt species={pet?.species} pose="reward" />}
          {notice}
        </p>
      )}
      {loading && <p role="status">正在读取成长记录…</p>}
      {scope === "demo" && (view === "home" || view === "all") && (
        <section className="card demo-controls">
          <h2>演示游乐场</h2>
          <p>
            以下均为模拟数据，成长和金币与真实记录完全分开。健康编辑和 AI
            聊天仅在「我的记录」中使用。
          </p>
          <label>
            演示阶段
            <select
              value={demoStage}
              onChange={(e) => setDemoStage(e.target.value as Stage)}
            >
              {Object.entries(stageNames).map(([v, n]) => (
                <option key={v} value={v}>
                  {n}
                </option>
              ))}
            </select>
          </label>
          <label>
            演示伙伴
            <select
              value={species}
              onChange={(e) => setSpecies(e.target.value as "cat" | "dog")}
            >
              <option value="cat">猫咪</option>
              <option value="dog">小狗</option>
            </select>
          </label>
          <label>
            演示金币
            <select value={funds} onChange={(e) => setFunds(e.target.value)}>
              <option value="standard">充足金币</option>
              <option value="empty">金币不足场景</option>
            </select>
          </label>
          <button
            disabled={busy || loading}
            onClick={() =>
              void act(
                "/game/demo/reset",
                { stage: demoStage, species, funds },
                "POST",
                "演示已重置，真实记录未改变。",
              )
            }
          >
            重置演示
          </button>
        </section>
      )}
      {pet && (view === "home" || view === "all") && (
        <section className="pet-card valley-scene" aria-label="宠物主页">
          <ValleyClouds />
          <div className="pet-copy">
            <WoodTag><PixelIcon name="home" size={18} /> {scope === "demo" ? "演示小屋" : "伙伴小屋"}</WoodTag>
            <h2>嗨，我是 {pet.name}</h2>
            <p>散步、休息，或者只是陪我坐一会儿，都很好。</p>
            {game && (
              <>
                <div className="pet-tags">
                  <span>
                    {stageNames[game.progression.stage]} · Lv.
                    {game.progression.level}
                  </span>
                  <span>{game.mood}</span>
                  <span>{game.vitality}</span>
                </div>
                <div className="xp">
                  <span>
                    累计 XP{" "}
                    <b data-testid="total-xp">
                      {game.progression.total_xp.toLocaleString()}
                    </b>
                  </span>
                  <span>
                    下一级还需{" "}
                    {game.progression.xp_to_next_level.toLocaleString()} XP
                  </span>
                </div>
                <progress
                  aria-label="等级进度"
                  max={game.progression.level_cost}
                  value={game.progression.progress_in_level}
                />
                <p className="unlock-note">{game.progression.next_unlock}</p>
                {game.progression.xp_stage !== game.progression.stage && (
                  <p className="muted">
                    历史修订已重算经验，已解锁的成长阶段与徽章保留。
                  </p>
                )}
                <label className="appearance-picker">
                  外观形象
                  <select
                    aria-label="外观形象"
                    disabled={busy || loading}
                    value={game.progression.appearance_stage}
                    onChange={(e) =>
                      void act(
                        "/pets/appearance",
                        { stage: e.target.value },
                        "PATCH",
                        "形象已切换，实际成长阶段不变。",
                      )
                    }
                  >
                    {(Object.keys(stageNames) as Stage[]).map((s) => (
                      <option
                        key={s}
                        value={s}
                        disabled={!game.progression.unlocked_stages.includes(s)}
                      >
                        {stageNames[s]}
                        {game.progression.unlocked_stages.includes(s)
                          ? ""
                          : " · 未解锁"}
                      </option>
                    ))}
                  </select>
                </label>
                <button
                  className="primary interact-button"
                  disabled={busy || loading}
                  onClick={() =>
                    void act(
                      "/pets/interact",
                      {},
                      "POST",
                      `${pet.name} 蹭了蹭你的手，好开心！互动奖励可在今日任务领取。`,
                    )
                  }
                >
                  <PixelIcon name="heart" size={17} />
                  抚摸 {pet.name}
                </button>
                <small className="muted">
                  亲密度 {game.closeness}/100 · 不互动也不会扣分
                </small>
              </>
            )}
          </div>
          <div className="pet-scene">
            <ValleyPet species={pet.species} stage={game?.progression.appearance_stage || "baby"}
              resting={game?.rest_day ?? false} cue={cue} />
          </div>
        </section>
      )}
      {game && (
        <>
          <div className="coin-strip">
            <span>
              <PixelIcon name="coin" /> {scope === "demo" ? "演示金币" : "我的金币"}{" "}
              <strong data-testid="coin-balance">{game.balance}</strong>
            </span>
            <span>
              今日常规奖励 {game.daily_earned} / {game.daily_max}
            </span>
          </div>
          {view === "home" && (
            <section className="card task-summary">
              <h2><PixelIcon name="board" /> 今日任务进度</h2>
              <p>
                {game.tasks.filter((t) => t.claimed || t.claimable).length} /{" "}
                {game.tasks.length} 已完成 ·{" "}
                {game.tasks.filter((t) => t.claimed).length} 已领取
              </p>
              <progress
                aria-label="今日任务进度"
                max={game.tasks.length}
                value={
                  game.tasks.filter((t) => t.claimed || t.claimable).length
                }
              />
            </section>
          )}
          {(view === "tasks" || view === "all") && (
            <>
              <section className="card">
                <div className="section-title">
                  <h2>今日任务</h2>
                  <label className="rest-switch">
                    <input
                      type="checkbox"
                      checked={game.rest_day}
                      disabled={busy || loading}
                      onChange={(e) =>
                        void act(
                          "/settings/rest-day",
                          { rest_day: e.target.checked },
                          "PATCH",
                          "今天的节奏已更新。",
                        )
                      }
                    />
                    今天休息
                  </label>
                </div>
                <p className="muted">
                  {game.date} · {game.timezone} · 完成后领取，休息日不要求运动。
                </p>
                <div className="task-grid">
                  {game.tasks.map((t) => (
                    <article
                      className={`task-item ${t.claimed ? "claimed" : ""}`}
                      key={t.id}
                    >
                      <div>
                        <b>{t.name}</b>
                        <p>
                          {t.target !== null
                            ? `${t.current === null ? "未记录" : t.current.toLocaleString()} / ${t.target.toLocaleString()}`
                            : t.claimable || t.claimed
                              ? "已完成"
                              : "等待完成"}
                        </p>
                      </div>
                      <button
                        disabled={busy || loading || !t.claimable}
                        aria-label={`${t.name}奖励`}
                        onClick={() =>
                          void act(
                            `/tasks/${t.id}/claim`,
                            {},
                            "POST",
                            `已领取 ${t.reward} 金币。`,
                          )
                        }
                      >
                        {t.claimed
                          ? "已领取"
                          : t.paused
                            ? "休息中"
                            : t.claimable
                              ? `领取 +${t.reward}`
                              : `待完成 +${t.reward}`}
                      </button>
                    </article>
                  ))}
                </div>
              </section>
              <section className="card">
                <h2>按自己的节奏设目标</h2>
                <p className="muted">
                  初始值仅供演示，不是适用于所有人的运动建议。修改次日生效，已发奖励保留。
                </p>
                <form className="goals-form" onSubmit={saveGoals}>
                  <label>
                    每日步数目标
                    <input
                      required
                      type="number"
                      min="1"
                      max="1000000"
                      step="1"
                      value={steps}
                      onChange={(e) => setSteps(e.target.value)}
                    />
                  </label>
                  <label>
                    每日活动 kcal 目标
                    <input
                      required
                      type="number"
                      min="0.01"
                      max="100000"
                      step="any"
                      value={kcal}
                      onChange={(e) => setKcal(e.target.value)}
                    />
                  </label>
                  <button disabled={busy || loading}>保存明日目标</button>
                </form>
                {game.goals.pending && (
                  <p role="status">
                    {game.goals.pending.effective_date} 起：
                    {game.goals.pending.steps} 步 /{" "}
                    {game.goals.pending.active_kcal} kcal
                  </p>
                )}
              </section>
            </>
          )}
          {(view === "achievements" || view === "all") && (
            <>
              <section className="card">
                <div className="section-title">
                  <h2>
                    <PixelIcon name="star" size={20} /> 成就图鉴
                  </h2>
                  <span>
                    {game.achievements.filter((a) => a.unlocked).length} /{" "}
                    {game.achievements.length}
                  </span>
                </div>
                <div className="achievement-grid">
                  {game.achievements.map((a) => (
                    <article
                      key={a.id}
                      className={`achievement ${a.unlocked ? "unlocked" : ""}`}
                    >
                      <span
                        className="badge-art"
                        aria-label={a.unlocked ? "已解锁徽章" : "未解锁徽章"}
                      >
                        {a.badge === "footprint"
                          ? "♧"
                          : a.badge === "flame"
                            ? "✦"
                            : a.badge === "adult"
                              ? "♔"
                              : "❀"}
                      </span>
                      <b>{a.name}</b>
                      <span>
                        {a.unlocked
                          ? "已解锁"
                          : `${a.current.toLocaleString()} / ${a.threshold.toLocaleString()}`}
                      </span>
                      <progress
                        aria-label={a.name}
                        max={a.threshold}
                        value={Math.min(a.current, a.threshold)}
                      />
                      <small>
                        {a.reward
                          ? `一次性 +${a.reward} 金币${a.unlocked ? " · 已发放" : ""}`
                          : "成长纪念徽章 · 无金币"}
                      </small>
                    </article>
                  ))}
                </div>
              </section>
              <details className="card ledger" open={view === "achievements"}>
                <summary>金币流水 · 最近 50 笔</summary>
                <p className="muted">
                  记录奖励与购买收支；历史修订不重复发奖。
                </p>
                {game.ledger.length ? (
                  <ul>
                    {game.ledger.map((l) => (
                      <li key={l.id}>
                        <span>
                          {game.tasks.find((t) => t.id === l.reference_id)
                            ?.name ||
                            game.achievements.find(
                              (a) => a.id === l.reference_id,
                            )?.name ||
                            l.reference_id}
                          <small>
                            {new Date(l.created_at).toLocaleString("zh-CN", {
                              timeZone: game.timezone,
                            })}
                          </small>
                        </span>
                        <b>
                          {l.amount > 0 ? "+" : ""}
                          {l.amount}
                          <small>余额 {l.balance_after}</small>
                        </b>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p>还没有金币流水，领取第一份任务奖励吧。</p>
                )}
              </details>
            </>
          )}
        </>
      )}
    </div>
  );
}
