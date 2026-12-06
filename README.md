<p align="center"><img src="docs/valley/media/logo.png" width="92" height="92" alt="Lucky 的黑白边牧标志"></p>

# Lucky — AI 个性化健康管理助手

**Personal AI Health Companion · Agent Engineering · Reliable Task Execution**

Lucky 是一个个人 AI Agent 项目：结合用户健康记录、长期记忆与在线文献检索，生成可审阅的滚动七日计划，支持人工审批、执行跟踪和周期复盘。项目重点不止是对话，而是让多阶段任务具备可控执行、证据追溯、中断恢复及质量评测能力。

`Python` · `FastAPI` · `LangGraph` · `Pydantic` · `SQLite` · `ChromaDB` · `OpenJudge` · `React`

[产品演示](#产品演示) · [工程亮点](#agent-与后端工程亮点) · [系统架构](#系统架构) · [实验结果](#精选实测) · [快速开始](#快速开始)

## 项目亮点一览

| Agent 评测 | 任务可靠性 | 后端性能 |
| --- | --- | --- |
| **662 项**冻结版后端回归通过；**40/40 条**检索快照可离线回放 | **7 项**独立 Worker 故障及队列场景验证 | 历史健康记录写入 P95 **1657 → 517 ms**（下降 68.8%） |

以上是隔离环境及历史冻结版本的实测结果，不是生产 SLA 或医学准确率。详细口径见[评测结果](EVALUATION_RESULTS.md)及[脱敏证据](docs/release-evidence.json)。

![Lucky 的像素田园宠物小屋，桌面端实际运行截图](docs/valley/media/home.webp)

## 产品演示

![实际演示。轻拍 Lucky，保存健康日志，查询记录，创建七日计划，核对来源，执行并查看下一周期草稿](docs/valley/media/workflow.gif)

演示录自独立的合成环境。浏览器、后台任务和审批是真实应用流程，健康数据与模型回复使用合成测试样例。 [全部页面截图与复现步骤](docs/valley/README.md)

## 核心功能

| 入口 | 可以做什么 |
| --- | --- |
| **伙伴小屋** | 和黑白边牧互动，查看等级、经验、金币与今日任务。 |
| **Lucky 聊天** | 查询已记录的数据、查看工具结果与资料来源，确认规划需求或回看对话。 |
| **健康日志** | 录入步数、活动、睡眠及餐食，查看营养小计和记录缺口。 |
| **七日任务公告板** | 按天审阅计划与证据，编辑、批准、记录执行、做复盘并生成下一周期草稿。 |
| **杂货铺与旅行** | 用游戏金币收藏物品，解锁城市路线与成就。 |
| **账户与长期偏好** | 操作已确认的偏好，管理个人记录和会话。 |

## Agent 与后端工程亮点

| 实际问题 | 实现方案 |
| --- | --- |
| 模型自由调用工具容易失控，历史记忆可能过期 | 自研有界 Tool Calling Runtime，结合工具白名单、Pydantic 参数校验、调用预算与异常回注；ContextBuilder 管理分项上下文预算，版本化 Memory 与 epoch 校验防止旧回复写回。 |
| 多阶段计划需要暂停、人工确认及恢复 | LangGraph 编排收集、研究、草稿、校验、审批、发布六阶段，SQLite Checkpoint 保存状态；Interrupt、版本快照与幂等发布回执防止过期审批。 |
| 静态语料覆盖有限、引用可能不可靠 | BGE/BM25 混合召回、RRF 融合及可选 CrossEncoder 重排；在线研究接入 Europe PMC / PubMed，按来源资格、适用人群与引用 ID 校验区分研究参考和行动证据。 |
| Worker 崩溃、模型结果不确定与资源竞争 | 持久任务队列、Heartbeat、Lease、Fencing；Provider Journal 复用已完成回执，未知结果保留复核；滑动窗口、分层并发许可、有界 FIFO 实现背压。 |
| 修改模型或检索策略后如何发现退化 | EvalLab 提供确定性工具合同、冻结检索回放、端到端任务及 OpenJudge 辅助语义评分；RunTrace 关联执行阶段，记录延迟、Token 和估算成本。 |
| 如何限制业务写入及部署风险 | 模型提议与实际发布权限分离；受保护单机实例由 systemd 分别管理 API 和 Worker，支持版本化发布、配对加密备份及恢复演练。 |

## 系统架构

```mermaid
flowchart LR
    UI["React / Vite · Lucky"] --> API["FastAPI · 本地会话"]
    API --> Store[("SQLite · 记录、计划与 Memory")]
    API --> Queue[("持久任务")]
    Queue --> Worker["Worker · Lease / Fencing"]
    Worker --> Agent["Agent Runtime · ContextBuilder"]
    Worker --> Graph["LangGraph · 画像 → 研究 → 草稿 → 审批"]
    Agent --> Tools["Tool Calling · 本地混合检索"]
    Graph --> Research["Europe PMC / PubMed · 证据资格"]
    Graph --> CP[("Checkpoint")]
    Graph --> Store
    Tools --> Store
    Agent --> Provider["DeepSeek · Provider Journal"]
    Graph --> Provider
    Worker --> Trace["Trace / Harness"]
    Trace -. 离线验证 .-> Eval["EvalLab"]
```

## 精选实测

| 验证方向 | 历史结果与口径 |
| --- | --- |
| 自动化回归 | 冻结版本 662 项后端、52 项前端测试通过；17 项浏览器测试通过，另 2 项跳过。完整后端计数包含历史夹具，无历史夹具为 653 通过、2 跳过。 |
| Agent Eval | 60 项脚本模型合同用例（57/60 通过）；真实合成任务 8/8 基础工作流、7/8 严格规则，未自动发布。不能外推为普遍模型准确率。 |
| 在线研究回放 | 40/40 条冻结检索快照匹配；回放不联网。真实在线指定锚点 Top-5 未命中，详见评测报告。 |
| 任务恢复 | 7 项队列、重复提交、故障恢复、未知回执及 SQLite 锁场景验证；独立进程及合成 Provider。 |
| 健康记录写入优化 | V2.5，同机 20 VU × 60 秒 × 3 轮。P95 1657→517 ms，优化后 4470 次请求零失败；P50 上升。仅指记录写入，不是模型推理。 |
| 本地检索 A/B | 固定 38 Chunk，16 道保留题（10 正、6 负），实验策略 Recall@3 50%→70%，6 负例正确拒答；未作为默认部署策略。 |

[完整评测口径与失败案例](EVALUATION_RESULTS.md) · [脱敏证据摘要](docs/release-evidence.json) · [测试验收](TEST_ACCEPTANCE.md)

## 快速开始

需要 Linux、Python 3.11、Node 22 和 npm。首次安装需要下载依赖及固定版本的公开检索权重。**合成演示无需 API Key。**

```bash
python3.11 -m venv .venv-2
.venv-2/bin/python -m pip install -r requirements-release.lock.txt
(cd frontend && npm ci --ignore-scripts && npm run build)
.venv-2/bin/python -B scripts/prepare-rag-models.py

index=$(mktemp -d /tmp/lucky-demo-index-XXXXXX)
LUCKY_SYNTHETIC=1 LUCKY_EVIDENCE_CORE_ENABLED=1 LUCKY_RAG_INDEX_DIR="$index" \
  .venv-2/bin/python -B scripts/build-knowledge.py

instance=$(mktemp -d /tmp/lucky27-protected-qa-XXXXXX)
printf '首次登录链接保存在 %s/private/setup-link.txt\n' "$instance"
scripts/lucky-rc-demo "$instance" "$index" 18229
```

服务启动后，从另一终端读取实例的 `private/setup-link.txt`，只在自己的浏览器打开其中的地址并设置合成账户密码。后续访问 [本机 Lucky](http://127.0.0.1:18229/)，按 Ctrl+C 停止演示。

## 深入阅读

- [产品截图、素材来源与浏览器复现](docs/valley/README.md)
- [API 与示例](docs/API.md) · [规划工作流源码](backend/planning/workflow.py) · [在线研究步骤](backend/planning/research_step.py)
- [限流、并发与背压专题](docs/lucky-final-technical/14_RATE_LIMITING_AND_BACKPRESSURE.md) · [Worker 源码](backend/tasks/worker.py)
- [EvalLab 复现](evaluation/evallab/README.md) · [技术亮点与面试追问](INTERVIEW_PROJECT_HIGHLIGHTS.md) · [浏览器验收](docs/valley/VALIDATION.md) · [基线验收](TEST_ACCEPTANCE.md)

## 适用范围

Lucky 面向单机个人健康习惯管理。计划需要明确审批，专业健康适宜性保留待审核状态。MCP、LangChain、多角色与语义 Judge 保留为独立实验。合成模式使用独立数据目录。项目未声明开源许可证。
