import PlanCenter from "./PlanCenter";
import MemoryPanel from "./MemoryPanel";
import { ChatEvidence, ReplyText } from "./ChatEvidence";
import { useEffect, useState, useRef, type FormEvent } from "react";
import {
  PawPrint,
  Activity,
  MessageCircle,
  ArrowUpRight,
  Footprints,
  Flame,
  Moon,
  Send,
  Plus,
  Leaf,
  Check,
  RefreshCw,
  MapPin,
  ShoppingBag,
} from "lucide-react";
import {
  api,
  post,
  ApiError,
  showValue,
  type Pet,
  type Day,
  type Summary,
  type Message,
  type ChatResult,
} from "./api";
import PetArt from "./PetArt";
import ShopPage from "./ShopPage";
import TravelPage from "./TravelPage";
import GamePanel, { type Game } from "./GamePanel";
import PlanIntakeCard from './PlanIntakeCard';
import TaskPanel from './TaskPanel';
import {configureTasks} from './api';
const CONVERSATION_KEY = "lucky.conversation.v1";
const errorText = (e: unknown) =>
  e instanceof Error ? e.message : "操作失败，请稍后重试。";

function App() {
  const [tasksEnabled,setTasksEnabled]=useState(false);
  const [planningEnabled, setPlanningEnabled] = useState(false);
  const [rollingEnabled, setRollingEnabled] = useState(false);
  const [productEnabled,setProductEnabled]=useState(false),[activePlanId,setActivePlanId]=useState<string|undefined>();
  const [pet, setPet] = useState<Pet | null>(null),
    [summary, setSummary] = useState<Summary | null>(null);
  const [game, setGame] = useState<Game | null>(null),
    [loading, setLoading] = useState(true),
    [error, setError] = useState("");
  const [synthetic, setSynthetic] = useState(false);
  const [chatVisited, setChatVisited] = useState(false);
  const [tab, setTab] = useState("home"),
    [section, setSection] = useState("records"),
    [demo, setDemo] = useState(false);
  const [refresh, setRefresh] = useState(0),
    [modelReady, setModelReady] = useState(false);
  const scope = demo ? "demo" : "real";
  async function load() {
    setLoading(true);
    setError("");
    try {
      const [p, s, h] = await Promise.all([
        api<{ pet: Pet | null }>("/pets/current"),
        api<Summary>("/health/summary"),
        api<{ llm_configured: boolean; synthetic?: boolean; planning_enabled?: boolean; planning_rolling_enabled?: boolean;agent_product_enabled?:boolean;tasks_enabled?:boolean }>("/healthcheck"),
      ]);
      setPet(p.pet);
      setSummary(s);
      setModelReady(h.llm_configured);
      setSynthetic(!!h.synthetic);
      setPlanningEnabled(!!h.planning_enabled);
      setRollingEnabled(!!h.planning_rolling_enabled);
      setProductEnabled(!!h.agent_product_enabled);
      setTasksEnabled(!!h.tasks_enabled);configureTasks(!!h.tasks_enabled);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setLoading(false);
    }
  }
  useEffect(() => {
    void load();
  }, []);
  async function healthSaved() {
    setSummary(await api<Summary>("/health/summary"));
    setRefresh((n) => n + 1);
  }
  const today = summary?.days.at(-1);
  const titles: Record<string, string> = {
    home: "每一天，都有陪伴。",
    health: "健康与任务",
    travel: "和 Lucky 一起看世界",
    shop: "给日常一点小惊喜",
    chat: "今天，想和 Lucky 聊些什么？",
    plan: "把健康习惯，变成每天的小安排",
  };
  function go(next: string) {
    window.scrollTo(0, 0);
    if (next === "chat") setChatVisited(true);
    setTab(next);
  }
  const metrics = (
    <div className="metrics">
      <Metric
        icon={<Footprints />}
        title="今日步数"
        value={showValue(
          demo
            ? game?.scope === "demo"
              ? game.tasks.find((t) => t.id === "daily_steps_goal")?.current
              : null
            : today?.steps,
        )}
        unit="步"
        tone="mint"
      />
      <Metric
        icon={<Flame />}
        title="活动消耗"
        value={showValue(
          demo
            ? game?.scope === "demo"
              ? game.tasks.find((t) => t.id === "daily_active_kcal_goal")
                  ?.current
              : null
            : today?.active_kcal,
        )}
        unit="kcal"
        tone="peach"
      />
      <Metric
        icon={<Moon />}
        title="昨晚睡眠"
        value={showValue(demo ? null : today?.sleep_hours)}
        unit="小时"
        tone="lavender"
      />
    </div>
  );
  return (
    <div className="shell">
      <header className="topbar">
        <a className="brand" href="#" onClick={() => go("home")}>
          <span className="brand-mark">
            <PawPrint size={22} />
          </span>
          lucky<span className="brand-dot">.</span>
        </a>
        <nav aria-label="主导航">
          {[
            ["home", "我的伙伴", PawPrint],
            ["health", "健康与任务", Activity],
            ["travel", "旅行", MapPin],
            ["shop", "商城", ShoppingBag],
            ["chat", "Lucky 聊天", MessageCircle],
            ...(planningEnabled ? [["plan", "计划中心", Activity]] : []),
          ].map(([id, label, Icon]) => {
            const I = Icon as typeof PawPrint;
            return (
              <button
                key={String(id)}
                aria-current={tab === id ? "page" : undefined}
                className={tab === id ? "active" : ""}
                onClick={() => go(String(id))}
              >
                <I size={18} />
                <span>{String(label)}</span>
              </button>
            );
          })}
        </nav>
        <span className="local-badge">
          <i />
          本地单用户
        </span>
      </header>
      <main>
        {document.querySelector('meta[name="lucky-protected"]')&&<div className="release-shortcuts"><a href="/access/account">账户与隐私</a><a href="/access/review">健康建议核对</a></div>}
        {tasksEnabled&&<TaskPanel onOpenPlan={id=>{setActivePlanId(id);go('plan');}}/>}
        {synthetic && (
          <p role="status" className="card">
            Synthetic 合成环境：这里的健康、记忆、金币和旅行均为模拟测试数据。
          </p>
        )}
        <div className="page-heading">
          <div>
            <p className="eyebrow">LITTLE HABITS. LOVELY COMPANY.</p>
            <h1>{titles[tab]}</h1>
            <p className="muted">
              不用每次都做到最好。小小的日常，也值得被看见。
            </p>
          </div>
          <span className="date-badge">
            {summary?.today || "今天"}
            <small>{summary?.timezone}</small>
          </span>
        </div>
        <div className="mode-switch" aria-label="数据模式">
          <button
            className={!demo ? "selected" : ""}
            onClick={() => setDemo(false)}
          >
            我的记录
          </button>
          <button
            className={demo ? "selected" : ""}
            onClick={() => {
              setDemo(true);
              go("home");
            }}
          >
            演示游乐场
          </button>
          <span>
            {demo
              ? "模拟数据 · 独立金币、物品与旅行"
              : "仅手动记录参与正式成长与旅行"}
          </span>
        </div>
        {error && (
          <div className="alert" role="alert">
            {error}
            <button onClick={() => void load()}>重新连接</button>
          </div>
        )}
        {loading ? (
          <p role="status">正在迎接你的伙伴…</p>
        ) : (
          <div className={`page-body page-${tab}`} data-testid={`page-${tab}`}>
            {tab === "home" && (
              <>
                {pet || demo ? (
                  <GamePanel
                    key={scope}
                    scope={scope}
                    refresh={refresh}
                    view="home"
                    fallbackPet={demo ? null : pet}
                    onChange={setGame}
                  />
                ) : (
                  <section className="pet-card">
                    <div className="pet-copy">
                      <h2>遇见你的新伙伴</h2>
                      <p>给日常多一点温暖。从一只属于你的猫咪或小狗开始吧。</p>
                      <PetForm onCreated={setPet} />
                    </div>
                    <div className="pet-scene">
                      <PetArt />
                    </div>
                  </section>
                )}
                <section aria-label="今日健康摘要">
                  <div className="section-title">
                    <h2>今天的小记录</h2>
                    <span>
                      {demo || today?.is_demo
                        ? "演示数据"
                        : today?.recorded
                          ? "手动记录"
                          : "还没有记录"}
                    </span>
                  </div>
                  {metrics}
                </section>
                <div className="home-links">
                  <section className="card">
                    <h2>慢慢来，我一直都在。</h2>
                    <p>想聊聊今天的小事吗？</p>
                    <button className="primary" onClick={() => go("chat")}>
                      去聊天 <ArrowUpRight size={16} />
                    </button>
                  </section>
                  <section className="card">
                    <h2>照顾自己的小习惯</h2>
                    <p>记录、任务和成就，都在健康与任务里。</p>
                    <button
                      onClick={() => {
                        setSection("tasks");
                        go("health");
                      }}
                    >
                      查看今日任务
                    </button>
                  </section>
                </div>
              </>
            )}
            {tab === "health" && (
              <>
                <nav className="subnav" aria-label="健康子栏目">
                  {[
                    ["records", "健康记录"],
                    ["tasks", "每日任务"],
                    ["achievements", "成就"],
                  ].map(([id, label]) => (
                    <button
                      key={id}
                      className={section === id ? "selected" : ""}
                      aria-current={section === id ? "page" : undefined}
                      onClick={() => setSection(id)}
                    >
                      {label}
                    </button>
                  ))}
                </nav>
                {section === "records" &&
                  (demo ? (
                    <section className="card">
                      <h2>演示记录独立保存</h2>
                      <p>
                        在旅行页模拟今日步数，在伙伴页重置阶段。真实健康记录仅在「我的记录」中编辑。
                      </p>
                    </section>
                  ) : (
                    <>
                      {metrics}
                      <HealthPanel summary={summary} onSaved={healthSaved} />
                      <section className="card recent">
                        <div className="section-title">
                          <h2>过去 7 天</h2>
                          <span>未记录 ≠ 0</span>
                        </div>
                        <div className="table-scroll">
                          <table>
                            <thead>
                              <tr>
                                <th>日期</th>
                                <th>步数</th>
                                <th>活动 kcal</th>
                                <th>睡眠 h</th>
                                <th>来源</th>
                              </tr>
                            </thead>
                            <tbody>
                              {summary?.days.map((d) => (
                                <tr key={d.date}>
                                  <td>{d.date}</td>
                                  <td>{showValue(d.steps)}</td>
                                  <td>{showValue(d.active_kcal)}</td>
                                  <td>{showValue(d.sleep_hours)}</td>
                                  <td>
                                    {d.is_demo
                                      ? "演示"
                                      : d.recorded
                                        ? "手动"
                                        : "—"}
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      </section>
                    </>
                  ))}
                {section !== "records" &&
                  (pet || demo ? (
                    <GamePanel
                      key={scope}
                      scope={scope}
                      refresh={refresh}
                      view={section}
                      fallbackPet={demo ? null : pet}
                      onChange={setGame}
                    />
                  ) : (
                    <p className="card">
                      先到「我的伙伴」创建宠物，再开始任务与成就。
                    </p>
                  ))}
              </>
            )}
            {tab === "travel" && <TravelPage key={scope} scope={scope} />}
            {tab === "shop" && <ShopPage key={scope} scope={scope} />}
            {tab === "plan" && (demo ? <p className="card">请退出游戏演示模式再查看计划中心。隔离合成服务有单独的演示标记。</p> : <PlanCenter rollingEnabled={rollingEnabled} productEnabled={productEnabled} initialPlanId={activePlanId} />)}
            {tab === "chat" && planningEnabled && <button onClick={() => go("plan")}>创建或查看健康计划</button>}
            {tab === "chat" && demo && (
              <section className="card">
                <h2>演示模式不发送 AI 请求</h2>
                <p>切回「我的记录」即可继续原来的对话。</p>
              </section>
            )}
            {chatVisited && (
              <div hidden={tab !== "chat" || demo} className="chat-only">
                <ChatPanel
                  name={pet?.name || "Lucky"}
                  modelReady={modelReady}
                  onOpenPlan={id=>{setActivePlanId(id);go('plan');}}
                />
              </div>
            )}
          </div>
        )}
        <footer>
          <span>
            <PawPrint size={14} /> LUCKY · A LITTLE CARE, EVERY DAY
          </span>
          <span>一般健康习惯陪伴，不提供医疗诊断</span>
        </footer>
      </main>
    </div>
  );
}
function Metric({
  icon,
  title,
  value,
  unit,
  tone,
}: {
  icon: React.ReactNode;
  title: string;
  value: string;
  unit: string;
  tone: string;
}) {
  return (
    <div className="metric">
      <span className={`metric-icon ${tone}`}>{icon}</span>
      <p>{title}</p>
      <strong>
        {value}
        <small>{value === "未记录" ? "" : unit}</small>
      </strong>
    </div>
  );
}
function PetForm({ onCreated }: { onCreated: (pet: Pet) => void }) {
  const [name, setName] = useState(""),
    [species, setSpecies] = useState<"cat" | "dog">("dog"),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const r = await post<{ pet: Pet }>("/pets", { name, species });
      onCreated(r.pet);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <form className="pet-form" onSubmit={submit}>
      <div className="species-choice">
        <button
          type="button"
          aria-pressed={species === "dog"}
          onClick={() => setSpecies("dog")}
        >
          小狗
        </button>
        <button
          type="button"
          aria-pressed={species === "cat"}
          onClick={() => setSpecies("cat")}
        >
          猫咪
        </button>
      </div>
      <label className="sr-only" htmlFor="pet-name">
        宠物名字
      </label>
      <input
        id="pet-name"
        placeholder="给伙伴起个名字"
        required
        maxLength={30}
        value={name}
        onChange={(e) => setName(e.target.value)}
      />
      <button className="primary" disabled={busy || !name.trim()}>
        {busy ? "正在创建…" : "认识我的伙伴"}
        <ArrowUpRight size={17} />
      </button>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </form>
  );
}
function HealthPanel({
  summary,
  onSaved,
}: {
  summary: Summary | null;
  onSaved: () => Promise<void>;
}) {
  const [date, setDate] = useState(summary?.today || ""),
    [steps, setSteps] = useState(""),
    [kcal, setKcal] = useState(""),
    [sleep, setSleep] = useState(""),
    [source, setSource] = useState<"manual" | "demo">("manual");
  const [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [saved, setSaved] = useState(false),
    [conflict, setConflict] = useState(false);
  useEffect(() => {
    const d = summary?.days.find((x) => x.date === date);
    setSteps(d?.steps?.toString() || "");
    setKcal(d?.active_kcal?.toString() || "");
    setSleep(d?.sleep_hours?.toString() || "");
    setSource(d?.source || "manual");
  }, [date, summary]);
  const change = () => {
    setSaved(false);
    setConflict(false);
  };
  async function save(e?: FormEvent, confirm = false) {
    e?.preventDefault();
    setBusy(true);
    setError("");
    setSaved(false);
    try {
      await post<Day>("/health/daily", {
        date,
        steps: steps === "" ? null : Number(steps),
        active_kcal: kcal === "" ? null : Number(kcal),
        sleep_hours: sleep === "" ? null : Number(sleep),
        source,
        confirm_replace: confirm,
      });
      await onSaved();
      setSaved(true);
      setConflict(false);
    } catch (e) {
      setError(errorText(e));
      setConflict(e instanceof ApiError && e.code === "SOURCE_CONFLICT");
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="card health-form">
      <div className="section-title">
        <div>
          <h2>留下一点今天</h2>
          <p>活动消耗不含基础代谢；没记录的项目可以留空。</p>
        </div>
        <span className="outline-tag">手动录入</span>
      </div>
      <form onSubmit={save} onChange={change}>
        <div className="form-grid">
          <label>
            记录日期
            <input
              type="date"
              required
              max={summary?.today}
              value={date}
              onChange={(e) => setDate(e.target.value)}
            />
          </label>
          <label>
            步数
            <input
              type="number"
              min="0"
              max="1000000"
              step="1"
              placeholder="例如 8000"
              value={steps}
              onChange={(e) => setSteps(e.target.value)}
            />
          </label>
          <label>
            活动卡路里 · kcal
            <input
              type="number"
              min="0"
              max="100000"
              step="any"
              placeholder="例如 400"
              value={kcal}
              onChange={(e) => setKcal(e.target.value)}
            />
          </label>
          <label>
            睡眠时长 · 小时
            <input
              type="number"
              min="0"
              max="24"
              step="any"
              placeholder="例如 7"
              value={sleep}
              onChange={(e) => setSleep(e.target.value)}
            />
          </label>
        </div>
        <div className="form-bottom">
          <label className="checkbox">
            <input
              type="checkbox"
              checked={source === "demo"}
              onChange={(e) => setSource(e.target.checked ? "demo" : "manual")}
            />
            这是演示数据
          </label>
          <button
            className="primary"
            disabled={busy || !date || (!steps && !kcal && !sleep)}
          >
            {busy ? (
              "保存中…"
            ) : saved ? (
              <>
                <Check size={16} />
                已保存
              </>
            ) : (
              <>
                保存记录
                <Plus size={16} />
              </>
            )}
          </button>
        </div>
        <p className="form-note">
          同一天再次保存会覆盖该日记录，不会重复累加；留空项目保存为未知。
        </p>
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        {conflict && (
          <div className="conflict">
            <button
              type="button"
              onClick={() => void save(undefined, true)}
              disabled={busy}
            >
              确认覆盖当天记录
            </button>
            <button
              type="button"
              onClick={() => {
                setConflict(false);
                setError("已保留原记录。");
              }}
            >
              保留原记录
            </button>
          </div>
        )}
      </form>
    </section>
  );
}
function ChatPanel({
  name,
  modelReady,
  onOpenPlan,
}: {
  name: string;
  modelReady: boolean;
  onOpenPlan:(id:string)=>void;
}) {
  const [memoryOpen, setMemoryOpen] = useState(false);
  const scrollBox = useRef<HTMLDivElement>(null);
  const followReplies = useRef(true);
  const [cid, setCid] = useState<string | null>(() =>
      localStorage.getItem(CONVERSATION_KEY),
    ),
    [messages, setMessages] = useState<Message[]>([]),
    [input, setInput] = useState(""),
    [busy, setBusy] = useState(false),
    [historyLoading, setHistoryLoading] = useState(false),
    [error, setError] = useState(""),
    [trace, setTrace] = useState("");
  useEffect(() => {
    if (!cid) return;
    let active = true;
    setHistoryLoading(true);
    api<{ messages: Message[] }>(
      `/chat/history?conversation_id=${encodeURIComponent(cid)}`,
    )
      .then((r) => {
        if (active) setMessages(r.messages);
      })
      .catch((e) => {
        if (active) setError(errorText(e));
      })
      .finally(() => {
        if (active) setHistoryLoading(false);
      });
    return () => {
      active = false;
    };
  }, [cid]);
  useEffect(() => {
    if (scrollBox.current && followReplies.current)
      scrollBox.current.scrollTop = scrollBox.current.scrollHeight;
  }, [messages, busy]);
  function newChat() {
    setCid(null);
    localStorage.removeItem(CONVERSATION_KEY);
    setMessages([]);
    setError("");
    setTrace("");
    setHistoryLoading(false);
  }
  async function send(e: FormEvent) {
    e.preventDefault();
    if (!input.trim() || busy || historyLoading) return;
    setBusy(true);
    setError("");
    setTrace("");
    const question = input.trim();
    try {
      const r = await post<ChatResult>("/chat", {
        conversation_id: cid,
        message: question,
      });
      setMessages((m) => [
        ...m,
        { role: "user", content: question },
        {
          role: "assistant",
          content: r.reply,
          sources: r.sources,
          tools_used: r.tools_used,
          evidence_status: r.evidence_status,
          actions:r.actions,
        },
      ]);
      if (cid !== r.conversation_id) {
        localStorage.setItem(CONVERSATION_KEY, r.conversation_id);
        setCid(r.conversation_id);
      }
      setInput("");
      setTrace(
        r.tools_used.length
          ? r.tools_used.some((t) => t.status === "error")
            ? "部分数据查询失败，回答可能不完整。"
            : r.evidence_status &&
                !["not_requested", "cited"].includes(r.evidence_status)
              ? "本次知识证据不足，请查看回答中的提示。"
              : r.tools_used.some((t) => t.name === "search_health_knowledge")
                ? "已检索健康资料，请查看回答下方来源。"
                : "已查询本地记录"
          : "",
      );
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="card chat-card">
      <button
        className="memory-toggle"
        onClick={() => setMemoryOpen((v) => !v)}
        aria-expanded={memoryOpen}
      >
        {memoryOpen ? "收起记忆管理" : "记忆管理"}
      </button>
      {memoryOpen && <MemoryPanel />}
      <div className="chat-head">
        <div className="chat-avatar">
          <PawPrint size={24} />
        </div>
        <div>
          <h2>和 {name} 聊聊</h2>
          <span>
            <i />
            你的日常陪伴
          </span>
        </div>
        <button
          className="icon-button"
          title="开始新对话"
          aria-label="开始新对话"
          disabled={busy || historyLoading}
          onClick={newChat}
        >
          <Plus size={20} />
        </button>
      </div>
      <div
        className="messages"
        ref={scrollBox}
        aria-live="polite"
        onScroll={() => {
          const box = scrollBox.current;
          if (box)
            followReplies.current =
              box.scrollHeight - box.scrollTop - box.clientHeight < 80;
        }}
      >
        {historyLoading ? (
          <p className="muted">正在读取对话…</p>
        ) : messages.length ? (
          messages.map((m, i) => (
            <div key={i} className={`bubble ${m.role}`}>
              <small>{m.role === "user" ? "你" : name}</small>
              <ReplyText message={m} />
              {m.role === "assistant" && <ChatEvidence message={m} />}
              {m.role==='assistant'&&m.actions?.filter(a=>a.type==='plan_intake'&&a.intake_id).map(a=><PlanIntakeCard key={a.intake_id} intakeId={a.intake_id!} onOpen={onOpenPlan}/>)}
              {m.role==='assistant'&&m.actions?.filter(a=>a.plan_id&&!a.intake_id).map(a=><button key={a.plan_id} onClick={()=>onOpenPlan(a.plan_id!)}>打开对应计划</button>)}
            </div>
          ))
        ) : (
          <div className="chat-empty">
            <span>✦</span>
            <h3>有些小事，可以和我说。</h3>
            <p>
              问问今天的步数、背包和旅行，也可以聊聊有资料依据的饮食、活动和睡眠习惯。
            </p>
            <button onClick={() => setInput("Lucky，我今天走了多少步？")}>
              我今天走了多少步？
              <ArrowUpRight size={15} />
            </button>
            <button onClick={() => setInput("介绍一下我的宠物吧")}>
              介绍一下我的伙伴
              <ArrowUpRight size={15} />
            </button>
          </div>
        )}
        {busy && (
          <p className="thinking" role="status">
            Lucky 正在查询记录或核对健康资料，请稍等…
          </p>
        )}
      </div>
      {trace && (
        <p className="trace">
          <Check size={13} />
          {trace}
        </p>
      )}
      {!modelReady && (
        <p className="error" role="status">
          AI 尚未配置，宠物和健康记录仍可使用。
        </p>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <form className="chat-compose" onSubmit={send}>
        <label className="sr-only" htmlFor="chat-input">
          聊天内容
        </label>
        <textarea
          id="chat-input"
          placeholder="说点什么吧…"
          rows={2}
          maxLength={2000}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          disabled={busy}
        />
        <button
          aria-label="发送消息"
          disabled={busy || historyLoading || !input.trim() || !modelReady}
        >
          <Send size={19} />
        </button>
      </form>
      <p className="privacy-note">
        发送后，最近对话及查询到的数据将交给 DeepSeek
        生成回复。对话保存在本机，可另开新会话。
      </p>
    </section>
  );
}
export default App;
