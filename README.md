<p align="center"><img src="docs/valley/media/logo.png" width="92" height="92" alt="Lucky 的黑白边牧标志"></p>

# Lucky — Your AI Health Companion

**住在像素世界里的 AI 健康伙伴。**

![Lucky Valley 的宠物小屋。桌面端 1440px 实际运行截图](docs/valley/media/home.webp)

Lucky 把现实中的健康习惯和虚拟宠物成长放进同一个像素山谷。记录步数、睡眠或餐食，和 Agent 一起讨论目标，再结合健康记录、长期偏好和科学资料整理出一周的计划。你可以查阅依据、修改安排、亲自审批，并在一周后带着实际记录做复盘。

[观看演示](#产品演示) · [核心功能](#核心功能) · [系统架构](#系统架构) · [快速开始](#快速开始)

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

- **工具与上下文** · 自研 Agent Runtime 校验工具参数和调用预算。ContextBuilder 选择对话、健康记录和已确认 Memory。
- **证据到计划** · BGE 与 BM25 通过 RRF 融合，支持可选重排。专项研究按需查询 Europe PMC / PubMed。LangGraph 持久化草稿和审批中断，论文参考与可用于行动的证据分开保存。
- **任务恢复** · 独立 SQLite Worker 使用租约和 Fencing 保护提交。Provider Journal 复用已保存的模型结果，未知结果保留待核对状态。
- **背压与观测** · 滑动窗口限制提交频率，队列容量与并发 Permit 控制压力。知识索引按版本构建，公开资料可复用。Harness 记录任务 Trace，EvalLab 支持回归、A/B 和冻结重放。

## 系统架构

```mermaid
flowchart LR
    UI["React / Vite · Lucky Valley"] --> API["FastAPI · 本地会话"]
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

| 场景 | 结果 |
| --- | --- |
| 本地检索配对实验 | 38 Chunk，独立保留集有 10 个正例、6 个负例。Recall@3 从 50% 到 70%，6 个负例均正确拒答。 |
| 在线研究与真实模型 | 历史 E2E 工作流合同 8/8，进一步核对领域、日期、时长与槽位后 7/8。 |
| V2.5 健康写入 | 20 并发用户、每组 60 秒、重复三轮。P95 从 1657 ms 降到 517 ms，错误率从 11.86% 降至 0/4470。此次对照的 P50 上升。 |
| Valley 浏览器验收 | 1440px 桌面端走完登录、建档、聊天、人工审批、执行和下一周期。390px 移动端验证主页面导航、横向溢出及减少动画设置。 |

[完整评测口径与失败案例](EVALUATION_RESULTS.md) · [脱敏证据摘要](docs/release-evidence.json)

## 快速开始

需要 Linux、Python 3.11、Node 22 和 npm。首次安装需要下载依赖及固定版本的公开检索权重。**合成演示无需 API Key。**

```bash
python3.11 -m venv .venv-2
.venv-2/bin/python -m pip install -r requirements-release.lock.txt
(cd frontend && npm ci --ignore-scripts && npm run build)
.venv-2/bin/python -B scripts/prepare-rag-models.py

index=$(mktemp -d /tmp/lucky-valley-index-XXXXXX)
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
- [EvalLab 复现](evaluation/evallab/README.md) · [技术亮点与面试追问](INTERVIEW_PROJECT_HIGHLIGHTS.md) · [Valley 验收](docs/valley/VALIDATION.md) · [基线验收](TEST_ACCEPTANCE.md)

## 适用范围

Lucky 面向单机个人健康习惯管理。计划需要明确审批，专业健康适宜性保留待审核状态。MCP、LangChain、多角色与语义 Judge 保留为独立实验。合成模式使用独立数据目录。项目未声明开源许可证。
