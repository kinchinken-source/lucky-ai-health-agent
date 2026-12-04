# Lucky API · Phase 1 + Phase 2

本地单用户（user_id=1），JSON，默认上海时区（LUCKY_TIMEZONE）。客户端不能传 user_id。没有公网身份验证，不可把开发服务直接公开。运行 `scripts/backend.sh` 后 OpenAPI 位于 http://127.0.0.1:18010/docs。

| 方法 | 路径 | 请求/响应 | 状态 |
|---|---|---|---|
| GET | /api/healthcheck | status/mode/timezone/today/llm_configured/model；存活检查，不调用模型 | 200 |
| POST | /api/pets | `{name, species: cat或dog}` → `{pet}` | 201；已有宠物409；输入错误422 |
| GET | /api/pets/current | `{pet: null或宠物对象}` | 200 |
| POST | /api/health/daily | `{date,steps?,active_kcal?,sleep_hours?,source?,confirm_replace?}` → 当日记录 | 200（保存/覆盖）；来源冲突409；无效或未来日期422 |
| GET | /api/health/summary | `{today,timezone,days:[7个日历日]}` | 200 |
| POST | /api/chat | `{message,conversation_id?:UUID}` → `{conversation_id,reply,tools_used,usage}` | 200；未知会话404；同会话处理中409；模型错误502/503/504 |
| GET | /api/chat/history | 必填 query conversation_id → `{conversation_id,messages}`，最近20条 | 200；未知会话404；无效UUID422 |

错误统一外形：`{"error":{"code":"...","message":"安全且可读的说明"}}`。422 额外返回 fields，不返回用户原始输入或内部异常。

健康写入为整日替换语义，未填写字段保存为 null，至少填写一项；不是增量 PATCH。steps 必须非负整数（不接受数字字符串或布尔值）；active_kcal 非负有限数；sleep_hours 为0–24小时。步数100万、活动kcal10万是防误输技术上限，不是推荐运动目标。日期不得晚于配置时区的今日。健康数据来源 manual/demo 为必选语义，默认manual；is_demo 由后端从 source 派生，不接受客户端另传。跨来源覆盖需 confirm_replace=true，未确认不写入。

用户新会话时省略 conversation_id，成功后采用服务器生成 UUID；显式给出不存在的 UUID 不创建会话。失败不保存半轮，成功时问答同事务入库。完整历史保存在新 SQLite，模型和历史端点只取最近20条；没有长期记忆/删除管理功能。客户端只把 conversation_id 保存在 localStorage，不把聊天正文或 API Key 存在那里。

工具无参数且禁止额外字段：get_pet_status 读取实际 pets；get_today_health 读取用户1的当日 daily_health。无宠物/无健康记录不捏造，返回null/recorded=false。工具只读，无任意SQL或任意函数执行。总工具调用最多6次，最多7次模型请求（含最后收束）；调用预算按调用次数而非轮数计。工具超时3s，SQLite锁等待2s，模型单请求45s，总Agent90s，SDK重试0；可配置模型及总超时，不自动更换模型。

同会话忙状态只在单进程内生效，因此目前只运行一个 Uvicorn worker。跨进程会话并发控制、聊天请求幂等、用户认证、速率限制及聊天删除策略留待后续，不在本地 Phase 1 中假装已完成。


## Phase 2 API

除demo/reset以外，下列接口支持 `scope=real|demo` 查询参数，默认real；无全局模式状态。健康/聊天始终使用原始数据域，演示游乐场不调用它们。`GET /pets/current` 保持原有响应形状，返回真实宠物当前成长字段。全部数值在服务端计算，客户端不能提交余额/XP/成就奖励。

| 方法 | 路径 | 请求/响应 |
|---|---|---|
| GET | /api/game/summary | 完整GameSummary：pet、progression、balance、daily_earned/max、tasks、achievements、最近50笔ledger、goals、mood/vitality/closeness/rest_day、date/timezone/is_demo |
| GET | /api/pets/progression | Progression，含XP、等级、当前级起点/下一级门槛/差额、实际阶段、当前XP对应阶段、外观、已解锁阶段/资格和后续玩法预告 |
| PATCH | /api/pets/appearance | `{stage: baby|youth|adult}` → GameSummary；未解锁409 |
| POST | /api/pets/interact | 无参数 → GameSummary；当日首次互动增加亲密度，金币仍需领取 |
| POST | /api/game/check-in | 无参数 → GameSummary；当日见面幂等记录，金币仍需领取 |
| GET | /api/tasks/daily | DailyTask数组：id/name/reward/completed/claimed/claimable/paused/target/current |
| POST | /api/tasks/{task_id}/claim | 无参数 → GameSummary；重复已领返回200且余额不变，未满足409，不存在404 |
| GET | /api/achievements | Achievement数组：id/name/metric/threshold/current/reward/badge/unlocked/unlocked_at |
| GET | /api/coins/ledger | LedgerEntry数组，倒序；limit默认50、最大100，可用before_id游标取更早记录 |
| PATCH | /api/settings/goals | `{steps:正整数,active_kcal:正有限数}` → GameSummary；次日生效，当日目标不变 |
| PATCH | /api/settings/rest-day | `{rest_day:bool}` → GameSummary；仅设置今日 |
| POST | /api/game/demo/reset | `{stage: baby|youth|adult,species:cat|dog}` → demo GameSummary；只重置独立演示域 |

不存在宠物时动作返回409；summary允许pet=null。非法字段/枚举/范围返回422，SQLite错误503。成功修改200。每日任务ID：daily_login、daily_steps_goal、daily_active_kcal_goal、daily_pet_interaction。成就ID形如steps_total:10000、kcal_total:10000、growth:youth。

健康写入、XP重算、首次成就解锁/发奖在同一事务。成长查询会幂等同步派生状态和当日目标快照；不因此领取每日金币。Agent的两个工具仍只查询真实数据，不触发写入或切换演示。宠物工具的心情字段为最后一次界面状态同步的快照，成长字段在健康写入时同步。

所有日结算动作使用请求开始时的UTC时刻映射到配置时区的日期，同一事务内不会跨午夜混用日期。时间戳采用UTC，日期字段为本地自然日。跨日期健康数据累计计入成长与成就，历史日任务不能补领。更改LUCKY_TIMEZONE不重新划分已有日期，正式跨时区旅行设置迁移未实现。

币值与阈值只读取`config/game.yaml`；详见`PHASE2_RULES.md`。相同事件通过`UNIQUE(scope,event_key)`保证幂等，发奖使用写事务串行化。成长只发徽章、不生成0金额流水。账本接口不返回健康证明正文；发奖依据和修订审计只在本地数据库保存，不写应用日志。

## Phase 3增量API

原有接口保留。以下商城/旅行汇总包含页面所需目录、状态和最近历史，避免再建平行货币系统。

| 方法 | 路径 | 请求/响应 |
|---|---|---|
| GET | /api/shop?scope=real或demo | ShopSummary：balance/products/inventory/purchases（最近50笔） |
| POST | /api/shop/purchases?scope=real或demo | `{item_id,request_id:UUID}` → `{purchase_id,replayed,shop}`；每次1份 |
| GET | /api/travel?scope=real或demo | TravelSummary：unlocked/routes/current/cities/history/events/today_steps/balance/diary |
| POST | /api/travel/trips?scope=real或demo | `{route_id,request_id:UUID}` → `{trip_id,replayed,travel}` |
| POST | /api/game/demo/steps | `{steps:0..1000000整数}` → demo TravelSummary；绝对替换今日模拟步数，不累加 |
| GET | /api/travel/diary | `{available:false,message}`，明确未实现AI日记，不调用LLM |

`POST /game/demo/reset`新增可选`funds=standard|empty`，默认standard；余额最终设为配置的3000或0，调整记demo账本。重置会清除demo物品/购买/行程/城市/事件，再建立模拟场景；真实域不动。

Products含item_id/name/category/price/description/icon/repeatable/city_id/unlocked/owned/purchasable。category为food/toy/clothing/furniture/decor/souvenir；前端据此筛选。city_id非空表示需要指定城市解锁。价格只取服务器配置，客户端提交price/quantity等额外字段422。

余额不足、城市未解锁、不可重复收藏、幂等键关联不同商品/路线、未成年出发、已有active行程均409；未知商品/路线404；输入无效422；数据库错误503。购买与出发成功200，幂等重复返回200且replayed=true。失败不会留下半笔扣币、物品或旅行解锁。UUID作用域为(scope,request_id)，相同编号可在隔离域分别使用。

TripView包含启程时间/日/时区、start_steps（可为null）、完整路线和节点门槛快照、eligible_steps、completed_nodes、current_node、node_progress、status及completed_at。抵达事件与金币在健康写入的同一事务中结算；查询也可幂等同步。已完成旅行冻结为历史，返回最近50条，事件最近100条；完整数据保留在DB。出发地不发奖励。

**Phase 3账本兼容变化**：GET /coins/ledger和GameSummary.ledger的amount现在可为负数；event_type增加purchase/city/travel/demo。底层coin_ledger的原amount仍为正数，新增direction默认+1，净变动=amount×direction。API使用净变动，balance_after保存实际余额快照。现有正奖励响应不变。

游戏配置v1.1按本轮要求采用启程日快照规则，覆盖PRD v1.0旧的“从次日起计”默认；详细解释和示例见PHASE3_RULES.md。所有游戏动作无需LLM，现有聊天工具仍只读，不新增商城/旅行写工具。

## Phase 4 Agent / RAG

`POST /api/chat` request remains `{message, conversation_id?}`. Response adds:

- `sources`: server-verified citation objects `{id,title,organization,url,section,published,kb_version,excerpt}`. Only IDs actually retrieved in this turn may appear.
- `evidence_status`: `not_requested`, `cited`, `insufficient`, `unavailable`, or `invalid_citation`.
- `tools_used`: existing `{name,status}` list now includes six business tools and `search_health_knowledge`.
- `usage.latency_ms`: whole Agent latency; existing model request and token counts remain.

`GET /api/chat/history?conversation_id=UUID` returns these source/tool/evidence fields for each saved assistant message, including after reload. Old messages have empty metadata. A valid citation ID is not a guarantee of semantic entailment; inspect the excerpt.

`GET /api/knowledge/status` returns version, configured reranker, scope and `index_ready`. `model_runtime_verified=false` explicitly means this lightweight check does not load models; a successful search is required to verify inference availability.

Business tools `get_today_health`, `get_health_trend`, `get_pet_status`, `get_inventory`, `get_travel_status`, `get_daily_tasks` accept only `{}`. No model-selectable user or demo scope. `search_health_knowledge` accepts `{query: string}` (2–300 characters). There is no public ingestion or arbitrary URL retrieval endpoint, and no Agent write tool.

Tool failures use `{error:{code,message}}`: UNKNOWN_TOOL, INVALID_TOOL_ARGUMENTS, TOOL_TIMEOUT, TOOL_FAILED, KNOWLEDGE_UNAVAILABLE or KNOWLEDGE_BUSY. Provider malformed calls produce HTTP 502 INVALID_TOOL_CALL. Total budget remains 6 calls, including duplicates, with identical successful calls cached within the turn. Knowledge search default deadline 30s; total Agent deadline 90s. Failure/insufficient evidence can yield a successful chat response containing an explicit fallback and empty sources rather than invented health advice.


## Phase 5A Memory / Context

当前固定本地user1，以下接口是用户主动管理操作，不是Agent工具，不开发跨账户授权。Schemas见 `backend/models/memory.py`，路由见 `backend/api/memory.py`。

| 方法 | 路径 | Schema / 行为 |
|---|---|---|
| GET | `/api/memories?include_history=false` | `MemoryView[]`；当前/待确认，可选择历史，不返回已清空内容 |
| POST | `/api/memories` | `{slot,content}`，201；手动确认/替换 |
| POST | `/api/memories/{UUID}/approve` | `{version}`，200；审核待确认候选 |
| PATCH | `/api/memories/{UUID}` | `{content,version}`，200；编辑，旧版归档 |
| DELETE | `/api/memories/{UUID}?version=正整数` | 204；清空同槽位所有版本，建立删除边界 |

slot为diet/activity/style/routine/pet_event/travel_event。content为1～160字符，并经过保守内容校验。MemoryView含id/user_id/kind/slot/content/status/source/source_message_id/conversation_id/created_at/updated_at/expires_at/version/synthetic/expired/label。来源用户自述不是健康或旅行的权威业务状态。

版本冲突、过期候选、过时候选409；未知/已清空ID404；内容或参数不合规422。事务中版本检测与单槽位active唯一约束共同防止并发覆盖。删除后的原始聊天仍在历史接口中显示，但其内容不会通过Context或摘要回流到模型；用户主动重建槽位可重新启用。

`POST /api/chat` 的请求保持不变。成功回复仍保存原有引用/工具/usage，同时从本次用户消息产生待审核候选。新增 `usage.context_input_estimate` 及 `source_{system,memory,summary,dialogue,business_tools,rag_evidence,tool_calls,tool_schema,framing}_estimate`，均为保守字节代理，非可计费Token。来源统计为最后一次模型调用输入，prompt/completion/total_tokens为整轮API返回用量汇总。

Agent运行中记忆改变返回409 `CONTEXT_CHANGED`，旧回复不写入数据库；缩减可选上下文后仍超预算返回422 `CONTEXT_BUDGET_EXCEEDED`；单工具结果过大返回工具错误 `CONTEXT_TOOL_TOO_LARGE`。删除/修改使旧摘要失效，最终save_turn再次校验epoch以封闭生成与保存之间的竞态。

`GET /api/healthcheck`增加synthetic布尔值，合成环境网页会显示标记。没有公开私人Prompt查看API，也没有新增LLM写业务状态/记忆工具。
