# 14 Rate Limiting、Concurrency Limiting 与 Backpressure

Lucky 的聊天入口使用 **60 秒滑动窗口计数**。Agent 与 Provider 的并发由 SQLite permit 管理，持久任务另有队列容量和 Worker 认领上限。SQLite 写事务还经过独立的进程内 FIFO。这些限制各自计算，释放某一项资源不会释放其他预算。

## 当前个人实例的准确配置

2026-11-19 16:29（Asia/Shanghai）只读核对了 API、独立 Worker 的实际运行路径，以及 11 个相关部署文件与发布清单的 SHA-256。运行提交为 `4e7285c51ada69d59384a7fca89575d945b88977`。下表区分保护发布显式设定的值与通用设置的回退值。对回退项仅核对进程中的指定环境变量与发布目录是否有 `.env`，这些变量在两进程中均未设置，发布目录也无 `.env`。实机未注入请求或执行压测。

| 控制项 | 生效值 | 口径 |
| --- | --- | --- |
| 持久任务及并发准入 | 均启用 | 保护发布显式设定。API 与 Worker 使用同一实例的业务 SQLite |
| Agent 请求速率 | 30 次 / 60 秒 | 单实例全局，仅 `kind='agent'` 的成功准入计数 |
| Agent / Provider 活跃 permit | 3 / 2 | API 与 Worker 跨进程共享，每个 kind 独立计数 |
| Agent / Provider 等待 permit | 各 12 个 | 每种资源独立的等待上限，活跃 permit 另计 |
| 会话 permit | 每个显式会话 ID 1 活跃、0 等待 | 先取得 Agent permit，再尝试会话 permit |
| permit 等待超时 / 轮询 | 2 秒 / 约 50 ms | 两个上下文入口独立计算 deadline，数据库阻塞或清理耗时可使请求总时长超过 2 秒 |
| 持久任务容量 | 12 条 `queued + running` 合计 | 例如 1 条运行时最多再容纳 11 条排队任务；终态不占这项容量 |
| Worker 并发 / 租约 | 1 条运行 / 15 秒 | 当前部署另有单独 Worker 进程，正常心跳约每 5 秒续租；开始执行后设置 240 秒任务超时控制 |
| Agent / Provider 调用预算 | 210 秒 / 90 秒 | 活跃 permit 的清理期限按 `max(210, 90) × 2 + 10 = 430` 秒生成。该期限用于清理遗留 permit，不是 HTTP 或任务执行 SLA |
| SQLite 写事务 | 连接缓存和公平写入启用，获取写锁预算 2 秒 | 每个进程的缓存各有一条最多 64 个等待者的写入队列；SQLite 本身继续仲裁进程间写锁 |
| Provider 退避 / 熔断 | 最多 1 次附加重试，基础退避 0.2 秒；熔断关闭 | 重试要求已明确拒绝。SDK 内置重试为 0 |

源码定位。[发布显式覆盖](../../backend/release/config.py#L49-L67) · [环境变量和默认值](../../backend/config.py#L116-L139) · [保护运行装配](../../backend/release/runtime.py#L9-L15) · [独立 Worker 入口](../../backend/release/worker.py#L6-L11) · [会话和其他 kind 的参数](../../backend/tasks/admission.py#L42-L44)

## 滑动窗口与四层去重

`Admission.try_enter` 先按 kind 检查活跃数和已有等待者。轮到本票拿 permit 后，且 kind 为 agent，才在同一 `BEGIN IMMEDIATE` 内清理 `admission_events.at < now - 60` 的事件，查本次 quota ID 是否已存在，然后统计 agent 事件。新 ID 且已达上限时抛出 `RATE_LIMITED`，否则 `INSERT OR IGNORE`，随后写入或晋升 permit。时钟使用 `time.time()`，恰好位于 60 秒边界的事件仍计数。同 ID 的记录不刷新原时间，释放 permit 也不删除计数。窗口可以短时用满，没有每秒固定补充令牌或 Redis 依赖。[事务与窗口算法](../../backend/tasks/admission.py#L12-L34) · [事件表与主键](../../backend/tasks/repository.py#L41-L49)

| 层级 | 使用的键 | 防住的重复 |
| --- | --- | --- |
| 提交任务 | 唯一 `request_key`（API 的 `idempotency_key`）及 `kind + 规范 JSON payload` 的 SHA-256 | 同键同输入直接返回原任务，包括队列已满时。同键不同内容返回 `409 IDEMPOTENCY_CONFLICT`。该判断先于插入与容量检查 |
| 聊天限流 | Worker 内用 `JOB.id`，同步请求用新建 UUID ticket | 同一持久任务在当前窗口重复准入只计一次，旧记录过期后可重新计数。相同会话或相同文本不会使两个同步请求去重 |
| 并发 permit | 单次进入上下文的 UUID ticket | 同一个等待者反复轮询复用自己的行。即使任务 ID 已被计数，重新取得 permit 仍受活跃数和队首规则约束 |
| Provider Journal | `(task_id, step)` 及请求哈希，包含模型和 Provider 类型 | 同一任务的同一步骤可回放已完成响应。输入变化返回 `TASK_INPUT_CHANGED`，结果未知返回 `PROVIDER_OUTCOME_UNKNOWN`。同步直连无 JOB 时没有这层回放 |

[任务入队和唯一键](../../backend/tasks/repository.py#L31-L66) · [负载校验](../../backend/tasks/api.py#L10-L28) · [限流键与忽略重复插入](../../backend/tasks/admission.py#L24-L33) · [任务上下文](../../backend/tasks/worker.py#L64-L76) · [模型回放键](../../backend/tasks/provider.py#L8-L36) · [模型与 Provider 身份绑定](../../backend/tasks/provider.py#L54-L61)

**计数覆盖范围。** 同步 `POST /api/chat` 和 Worker 的聊天任务通过同一个 `chat` 入口。持久任务提交只在 `POST /api/tasks` 检查容量与幂等，随后返回 202。Agent 滑动窗口在 Worker 执行聊天且尝试取得 Agent permit 时生效。已有聊天回执时 Worker 可直接返回。规划、科研、复盘调度到各领域入口，未统一取得 Agent permit。经 `ManagedProvider` 实际发送的聊天和规划模型请求仍竞争 Provider permit。普通 SQLite 读写、公共文献 HTTP 和本地 RAG 不纳入这条模型并发限额。[聊天准入与共享入口](../../backend/api/app.py#L192-L204) · [Worker 分发](../../backend/tasks/worker.py#L22-L63) · [Provider 包装](../../backend/tasks/provider.py#L54-L103)

同步聊天先取得 Agent permit 再竞争显式会话 permit。会话上限命中时可立即返回 `ADMISSION_QUEUE_FULL`，而本次 Agent 已准入事件仍留在窗口。业务函数内另有进程内 `busy` 会话保护，触发时返回 `409 CONVERSATION_BUSY`。[会话准入顺序](../../backend/api/app.py#L192-L201) · [进程内会话兜底](../../backend/api/app.py#L148-L161)

## 获取、等待、释放与接管

1. **发票。** sync 和 async_slot 各生成一个 UUID，计算等待 deadline。持久任务 owner 形如 `task_id:fence`，同步路径 owner 形如 `process:pid:ticket`。已经在等待且活跃数全满时，可先读状态再返回，避免每次轮询都抢写锁。[发票及只读快路径](../../backend/tasks/admission.py#L12-L20) · [上下文管理器](../../backend/tasks/admission.py#L45-L66)
2. **准入。** 开写事务清除过期 permit 后，按同 kind 的 `created_at, id` 取等待队首。只有存在空闲槽且没有队首或自己就是队首，才在当前事务标为 active。否则新等待者入队，等待者已达上限则返回 429。等待票过期时间为 deadline + 1 秒。排序依据登记的时间与 ID，不能用来断言网络到达的先后。[排队及晋升](../../backend/tasks/admission.py#L20-L39)
3. **释放。** 正常返回、异常或退出上下文时，`finally` 按票号删除 `resource_permits`，对 waiting/active 都适用。若进程异常退出或删除失败，后续准入会清理过期票。重复取得同一任务的模型响应通常绕过 Provider permit，因为 Journal 完成态在排队前返回。真实上游调用的 permit 从拿到后一直持有至上游结束并记账，异步调用取消时会尝试等待已发出的请求完成并保存结果。[释放与回收](../../backend/tasks/admission.py#L20-L21) · [上下文退出](../../backend/tasks/admission.py#L40-L66) · [Provider 异步回放和取消](../../backend/tasks/provider.py#L63-L92)
4. **接管。** Worker 二次或之后认领时清理旧 fence 下的遗留 permit。已无未完成 Provider Journal 时可清理旧 Provider permit，仍有 reserved 或 unknown 时让那条 Provider permit 保留到过期。任务租约与 permit 到期是两条时钟。Worker 以取消位、owner、fence 和运行态阻止旧执行者的业务副作用。[接管清理](../../backend/tasks/repository.py#L128-L141) · [Worker 启动执行](../../backend/tasks/worker.py#L64-L83) · [业务 fence 检查](../../backend/tasks/context.py#L6-L14)

## 三套 FIFO 的顺序与失败场景

| 顺序 | 谁排队、如何排序 | 失败及后果 |
| --- | --- | --- |
| **持久任务认领 FIFO** | `durable_tasks` 中 queued 的任务按 `created_at, id` 排序。Worker 先在进程内看活跃数，再由 `TaskRepository.claim` 写事务复查全库 running 上限并认领队首、增加 fence/attempts | 队满不创建新任务。取消 queued 立即腾位置，取消 running 先设置标记。租约到期后先处理过期 running，取消、重新 queued 或 attempts 达 3 转 needs_review。重排及手工 resume 都保留原 `created_at`，老任务可回到新任务前。排序约束认领，完成顺序还受同步调用、多个执行者和恢复影响 |
| **资源 admit FIFO** | `resource_permits` 对每个 kind 单独按 `created_at, id` 选等待队首，API 和 Worker 通过同一 SQLite 事务争用 | 可能满队列 429 或等待 503。任务被认领后仍可能等 permit 或被拒。队首资格和活跃槽位都满足后才查 Agent 速率 |
| **SQLite 写事务 FIFO** | 每个可写 `ConnectionCache` 的 `WriterAdmission` 用内存 deque 排序，线程追加后仅队首可进，活跃写者 1。此机制针对该缓存连接上从事务外显式执行的 `BEGIN IMMEDIATE`。API 和 Worker 有各自的 deque | 等待队列满或超时抛 `sqlite3.OperationalError`。本地排队与 SQLite 的 BEGIN 锁等待共享 2 秒预算，SQLite 仍可能被另一进程占用。BEGIN 失败、commit、rollback 或 close 后释放本地门。隐式事务或绕过该连接缓存的 SQL 仍由 SQLite 仲裁，未承诺跨进程 FIFO、所有 SQL 的全局顺序或任务完成顺序 |

[持久任务认领、续租、终态和恢复](../../backend/tasks/repository.py#L76-L127) · [Worker 认领循环](../../backend/tasks/worker.py#L111-L129) · [资源队首](../../backend/tasks/admission.py#L20-L39) · [写门队列和超时](../../backend/database/writers.py#L11-L32) · [缓存连接装配](../../backend/database/connections.py#L65-L93) · [SQLite 锁预算和释放](../../backend/database/timing.py#L5-L49)

**Worker 的锁错误边界。** 原生 SQLite BUSY/LOCKED 或精确文本 `database is locked`／`database table is locked` 会被 `busy()` 识别。认领时遇到这类错误，Worker 等约 100 ms 再试，终态落库最多尝试 3 次，必要时留给租约恢复。Python 写门手工抛出的 `database is locked: local writer queue full/timeout` 没有原生 SQLite 错误码，且不匹配精确文本，会走另一个分支。HTTP 直接受此错误仍由 SQLite 异常处理器映射为 503。现有 Worker 忙锁测试注入的是精确文本，不能算验证了写门超限时的自动重试。[Worker 匹配分支](../../backend/tasks/worker.py#L10-L21) · [终态提交重试](../../backend/tasks/worker.py#L89-L109) · [写门错误](../../backend/database/writers.py#L14-L29) · [Worker 忙锁测试](../../tests/test_performance_v24_tasks.py#L71-L86)

## 429、503 和 Retry-After

下表的 HTTP 状态和响应头适用于错误实际传播至对应 HTTP 边界时。

| HTTP | 错误码 | 触发条件 | Retry-After |
| --- | --- | --- | --- |
| 429 | `RATE_LIMITED` | Agent 的 60 秒窗口已满且 quota ID 未见 | `1` |
| 429 | `ADMISSION_QUEUE_FULL` | 资源等待队列满，或会话已占用且不允许等待 | `1` |
| 429 | `TASK_QUEUE_FULL` | 新入队或需重新入队的 resume 超过 `queued + running` 容量 | `1` |
| 503 | `ADMISSION_TIMEOUT` | 在等待预算内未获得 permit | `1` |
| 503 | `DATABASE_UNAVAILABLE` | 同步 API 捕捉到 SQLite 异常，例如 BEGIN 锁超时或本地写门超限 | `1` |
| 503 | `MODEL_UNAVAILABLE`（聊天）/ `MODEL_RATE_LIMIT`（规划） | 上游返回 429，经适配转换且重试后仍传播到 HTTP 边界 | `1` |
| 503 | `PROVIDER_CIRCUIT_OPEN` | 只有打开熔断功能、且熔断器当前拒绝时才可能返回。个人实例当前关闭熔断 | `1` |
| 503 / 429 | `MAINTENANCE` / `LOGIN_RATE_LIMIT` | 保护层维护或账户锁定，独立于任务与模型准入 | 分别为 `5` / `300` |

[通用业务异常头](../../backend/api/app.py#L92-L108) · [聊天上游错误映射](../../backend/agent/runtime.py#L110-L119) · [规划上游错误映射](../../backend/planning/provider.py#L96-L106) · [可选熔断](../../backend/tasks/circuit.py#L9-L17) · [保护层响应头](../../backend/release/web.py#L60-L64) · [登录锁定](../../backend/release/auth.py#L64-L80)

- **同步与异步错误形态。** 提交前拒绝会给对应的 HTTP 429/503。Worker 已接单后产生的 `RATE_LIMITED`、`ADMISSION_QUEUE_FULL` 或 `ADMISSION_TIMEOUT`，由 Worker 记录为 `failed + error_code`。轮询 `GET /api/tasks/{id}` 返回任务对象，没有原异常的 HTTP 状态或 Retry-After。前端可能把轮询失败包装成自己的 `ApiError(..., 503)`。数据库原始异常在通用 Worker 分支只保证有错误记录，可能成为 `TASK_FAILED`。[Worker 错误落库](../../backend/tasks/worker.py#L83-L110) · [任务查询 API](../../backend/tasks/api.py#L37-L42) · [前端轮询](../../frontend/src/api.ts#L14-L29)
- **本地拒绝与上游重试。** 本地 `AppError` 保存的是 `status`，Provider 的重试分类看上游的 `status_code`。因此本地准入 429 不会触发模型重试。Provider 准入阶段失败可删除还未出站的 reserved 记录。上游 429 或带 `before_accept=True` 的受控 503 可触发有限退避。一般超时、连接中断或无明确拒绝的 503 会保留 unknown 风险。两条真实模型 SDK 路径均关掉 SDK 重试。此固定的 HTTP 头不是剩余窗口时间，也不会被转成 Provider 的指数退避参数，前端 fetch 封装也未实现按该头自动重试。[AppError](../../backend/errors.py#L1-L4) · [重试分类、退避与保留记录](../../backend/tasks/provider.py#L30-L111) · [SDK 配置](../../backend/agent/runtime.py#L89-L95) · [规划 SDK 配置](../../backend/planning/provider.py#L70-L76) · [前端错误包装](../../frontend/src/api.ts#L40-L70)
- **已有任务的重试身份。** 建议先查原 `task_id`。提交响应丢失或入队前因容量被拒时，重试提交要使用相同 `idempotency_key`。同键重提交只查询旧状态，需要恢复原任务时走 `/resume` 并接受其预算与 unknown 检查。未知上游结果不应自动重买。[提交去重](../../backend/tasks/repository.py#L54-L66) · [可恢复条件](../../backend/tasks/repository.py#L114-L127)

## 测试与证据

| 证据 | 覆盖 | 源码入口 |
| --- | --- | --- |
| 冻结测试 | Agent 单槽、无等待返回 `ADMISSION_QUEUE_FULL`，释放活跃许可后仍命中速率窗口。该用例以单控制器测试，共享作用域由 SQLite 表及接线确认 | [test_global_admission_is_shared_and_rate_window_bounded](../../tests/test_performance_v24_provider.py#L45-L54) |
| 冻结测试 | 本地饱和无上游调用、熔断仍 closed；上游 429/明确拒绝的 503 可退避，未知不重试 | [test_local_saturation_does_not_open_upstream_circuit](../../tests/test_performance_v24_provider.py#L87-L95) · [test_explicit_retry_classification](../../tests/test_performance_v24_provider.py#L56-L68) |
| 冻结测试 | 队列容量、同键回放、首任务先领、终态释放、过期 owner 从 fence 接管、未知 Provider permit 的保留 | [任务容量与原子认领](../../tests/test_performance_v24_tasks.py#L13-L35) · [接管时清理 permit](../../tests/test_performance_v24_tasks.py#L116-L124) |
| 冻结测试 | 写线程 FIFO、满与超时删除等待者、BEGIN 失败释放、commit/rollback/close、20 线程一致性 | [SQLite 写门测试](../../tests/test_concurrency_v25_writers.py#L7-L59) |
| 冻结测试和历史 RC-FAULT | SQLite 真锁导致 API `503 DATABASE_UNAVAILABLE`，随后可恢复；独立服务队列满 429 并存在 Retry-After、实际约 2.007 秒等锁 | [SQLite 真实锁回归](../../tests/test_chat_concurrency.py#L165-L215) · [合成隔离服务故障脚本](../../performance/faults.py#L32-L44) · [锁超时记录逻辑](../../performance/faults.py#L77-L81) |
| 本次合成专项核对 | 实测下列四种 HTTP 响应和精确 `Retry-After: 1`，验证同任务在 60 秒内去重且不刷新时间、恰好在 60 秒边界仍计数、越过后放行。验证 Provider 后来登记的等待票不会越过前票 | [本次回执](ADMISSION_VERIFICATION.json) · [验证范围](../../EVALUATION_RESULTS.md) |

本次专项 HTTP 状态为 `429 RATE_LIMITED`、`429 TASK_QUEUE_FULL`、`429 ADMISSION_QUEUE_FULL` 及 `503 ADMISSION_TIMEOUT`。相关回归和专项均使用冻结源码、临时 SQLite 及合成模型。**42 项相关回归通过，0 失败、0 跳过**。用既有依赖环境从仓库根执行以下命令可复跑。个人实例只做配置和文件指纹核对。

```bash
python -m pytest -q tests/test_performance_v24_provider.py tests/test_performance_v24_tasks.py \
  tests/test_concurrency_v25_writers.py tests/test_concurrency_v25_connections.py \
  tests/test_chat_concurrency.py tests/test_release_v27_access.py
```
