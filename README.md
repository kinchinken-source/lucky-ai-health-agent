# Lucky · AI 健康习惯助手

[产品演示](#产品演示) · [功能](#功能) · [系统架构](#系统架构) · [快速开始](#快速开始) · [评测与测试](#评测与测试)

Lucky 把健康记录、科学资料和七日计划连成一个可操作的流程。用户可以和 Agent 讨论目标，在计划中心查看建议依据、修改草稿并亲自审批。记录这一周的执行和反馈后，Lucky 会把复盘交给下一周期，宠物成长与旅行提供日常互动。

## 产品演示

![Lucky 合成演示，从宠物首页进入七日草稿，手动审批发布后生成下一周期候选](docs/screenshots/rolling-workflow-demo.gif)

演示显示四个实际页面状态：宠物首页、七日草稿待审批、正式生效、下一周期草稿。数据和模型响应均来自隔离合成环境。 [查看静态截图](docs/screenshots/rolling-demo.png)

**可以亲手试一轮**

1. 按[快速开始](#快速开始)启动独立演示。设置本地账户后，进入「健康与任务」记一条合成记录，也可以在「Lucky 聊天」查询已经录入的数据。
2. 在「计划中心」保存确认过的画像，选择运动或营养目标并生成七日草稿。打开计划来源，检查约束和待复核提示。
3. 审阅当前版本后手动批准。发布后，在任务槽位记录完成、部分完成或跳过，并选择对应原因。
4. 周期结束后保存复盘、确认数据缺口，再生成下一周期候选。新草稿继续等待审批。

## 功能

| 使用入口 | 可以做什么 |
| --- | --- |
| **Lucky 聊天** | 查询健康数据，查看资料来源或提出规划需求，跟踪任务进度并读取已保存的回复。 |
| **健康与任务** | 记步数、活动热量和睡眠，查看近期趋势与数据缺口。 |
| **饮食记录与趋势** | 录入餐次、食品组成和克数，查看有数据支持的营养小计及未知条目。 |
| **计划中心** | 生成、编辑、审批七日活动或营养计划，记录执行、完成周复盘并建立下一周期。 |
| **长期偏好与隐私** | 确认、修改和删除偏好，查看账户与数据操作的作用范围。 |
| **伙伴、商城与旅行** | 养成宠物、查看成就、管理背包并推进城市旅行。 |

## 系统架构

```mermaid
flowchart LR
 UI["React / Vite"] --> Auth["本地登录与会话"] --> API["FastAPI"]
 API --> Queue[("SQLite 持久任务")]
 Queue --> Worker["独立 Worker"]
 Worker --> Agent["Agent Runtime"]
 Worker --> Plan["LangGraph 七日计划"]
 Agent --> Context["ContextBuilder · Memory"]
 Agent --> Tools["Pydantic 工具 · Hybrid RAG"]
 Agent --> Provider["DeepSeek · Provider Journal"]
 Plan --> Provider
 Plan --> Research["Europe PMC / PubMed · 证据资格"]
 Plan --> Checkpoint[("SQLite Checkpoint")]
 Tools --> Store[("业务 SQLite")]
 Plan --> Store
 Agent --> Trace["RunTrace"]
 Trace -. 合成验收 .-> Eval["EvalLab / OpenJudge"]
```

| 层 | 具体实现与源码 |
| --- | --- |
| **前端与 API** | React、TypeScript、Vite 和 FastAPI。业务接口、请求样例与错误形状见[API 文档](docs/API.md)。 |
| **聊天与上下文** | [Agent Runtime](backend/agent/runtime.py)执行工具循环。[ContextBuilder](backend/context/builder.py)按预算装配历史与已确认 Memory。 |
| **本地与在线研究** | [检索引擎](backend/rag/engine.py)支持 BGE、BM25、RRF 与可选 CrossEncoder。核心语料 13 个来源、38 个 Chunk。[规划研究](backend/planning/research_step.py)按需检索并保留研究收据。 |
| **规划和审批** | [LangGraph](backend/planning/workflow.py)保存节点状态，在人工审批处中断。[滚动周期业务层](backend/planning/rolling.py)管理发布、修改、执行和复盘。 |
| **持久任务** | [Worker](backend/tasks/worker.py)以 Lease 和 Fencing 保护认领、恢复和提交。[Provider Journal](backend/tasks/provider.py)复用已落盘的模型结果，并处理结果未知的请求。[限流、并发与背压](docs/lucky-final-technical/14_RATE_LIMITING_AND_BACKPRESSURE.md)记录队列和拒绝策略。 |
| **评测与实验** | [EvalLab](evaluation/evallab/README.md)复用项目 Runner，支持确定性评分、冻结重放和语义评分实验。MCP、LangChain 与多角色保留为独立实验。 |

### 从证据到七日计划

```mermaid
flowchart LR
 C["collect · 确认画像和周期"] --> R["research · 本地核心证据"]
 R -. 需要专项证据且已启用 .-> N["在线论文 · 资格判断"]
 R --> D["draft · 结构化候选"]
 N --> D
 D --> V["validate · 约束和引用"]
 V -->|待复核或拒绝| X["保留原因"]
 V -->|允许提交审阅| A["approval · 等待人工"]
 A -->|显式批准| P["publish · 生效"]
 P --> F["执行记录 · 复盘 · 下一周期"]
```

研究模式的两个开关配套启用。基础计划可用已审核证据，专项问题按需查 Europe PMC，在适用的失败或空结果分支回退 PubMed。研究收据与可用于行动的证据分别进入 Planner，新的论文参考保留 pending 资格状态。引用、人群或范围不满足时保留待复核原因。旧索引兼容路径仍支持 14 Chunk。

## 快速开始

需要 Linux、Python 3.11、Node 22 和 npm。在仓库根目录执行。首次安装会下载依赖和固定版本的公开 RAG 模型，**合成演示无需 DeepSeek API Key**。

```bash
python3.11 -m venv .venv-2
.venv-2/bin/python -m pip install -r requirements-release.lock.txt
.venv-2/bin/python -m pip check
(cd frontend && npm ci --ignore-scripts && npm run build)
.venv-2/bin/python -B scripts/prepare-rag-models.py

index=$(mktemp -d /tmp/lucky-rc-index-XXXXXX)
LUCKY_SYNTHETIC=1 LUCKY_EVIDENCE_CORE_ENABLED=1 LUCKY_RAG_INDEX_DIR="$index" \
  .venv-2/bin/python -B scripts/build-knowledge.py

instance=$(mktemp -d /tmp/lucky27-protected-qa-XXXXXX)
scripts/lucky-rc-demo "$instance" "$index" 18229
```

服务启动后，在另一终端读取该合成实例自己的 `private/setup-link.txt`，在浏览器打开里面的本机地址并设置演示密码。后续访问 [http://127.0.0.1:18229/](http://127.0.0.1:18229/)；用 Ctrl+C 结束演示。演示使用独立数据库、Checkpoint 和合成模型响应。

## 评测与测试

| 场景 | 已记录的结果与口径 |
| --- | --- |
| **本地检索 A/B** | 38 Chunk，独立保留集 16 题。10 个正例的 Recall@3 从 50% 到 70%，6 个负例均正确拒答。原开发集 MRR 从 .9773 降到 .9659。 |
| **在线研究与真实模型** | 历史真实 E2E 工作流合同 8/8，加入领域、日期、时长和槽位核对后 7/8。指定在线论文锚点未进入 Top-5，最终收据命中来自本地资料。 |
| **冻结重放** | 40 条在线研究快照可离线重放。重放检查结果一致性。 |
| **并发写入** | V2.5 健康写，20 VU、每格 60 秒、重复 3 轮。P95 从 1657 ms 降至 517 ms，错误率从 11.86% 降至 0/4470；P50 上升。 |
| **发布副本回归** | 后端 653 通过、2 项历史证据测试跳过，前端 52 通过、构建成功，Phase 2–4 浏览器回归 8 通过；另通过一次受保护环境的完整七日流程，含登录、人工审批、复盘与下一周期。 |

[证据口径和退出条件](EVALUATION_RESULTS.md) · [脱敏聚合数据](docs/release-evidence.json) · [EvalLab 复现](evaluation/evallab/README.md) · [回归范围](TEST_ACCEPTANCE.md)

```bash
DEEPSEEK_API_KEY= OPENAI_API_KEY= .venv-2/bin/python -B -m pytest
(cd frontend && npm test)
```

## 适用范围

Lucky 面向单机个人健康习惯管理。计划需要显式审批，专业健康适宜性保留待审核状态。多租户、设备心率接入、逐 Token 浏览器流和临床决策超出此版能力。历史统计和压测区分隔离合成、真实模型与冻结重放。

本发布副本基于冻结源码 `4e7285c51ada69d59384a7fca89575d945b88977`，收录可发布源码、合成示例、公开来源元数据和脱敏证据。项目未声明开源许可证。
