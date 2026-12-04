# Lucky AI Health Companion

一个受保护的单所有者健康与宠物 Web 应用，覆盖健康与餐食、长期偏好、工具聊天、宠物成长、商城与旅行、七日计划、人工审批、执行及复盘。本发布副本以冻结 RC 为源码基线，包含 Evidence → Planning 与两代 EvalLab。 [API](docs/API.md) · [合成演示截图](docs/screenshots/rolling-demo.png)

```mermaid
flowchart LR
 UI["React / Vite"] --> Auth["ProtectedApp"] --> API["FastAPI"]
 API --> Agent["Agent + ContextBuilder"]
 API --> Q[("SQLite 队列")]
 Q --> W["Worker · Lease / Fence"] --> Agent
 W --> Plan["LangGraph 计划"]
 API --> Plan
 Agent --> Tools["工具、Memory 和 Hybrid RAG"]
 Agent --> Provider["DeepSeek · Provider Journal"]
 Plan --> Provider
 Plan --> Research["公开文献 · 资格 · 收据"]
 Plan --> CP[("Checkpoint")]
 Tools --> DB[("业务 SQLite")]
 Plan --> DB
 Agent --> Trace["元数据 Trace"]
 Trace -. 合成验证 .-> Eval["EvalLab / OpenJudge"]
```

聊天走 `perform_chat → ContextBuilder → Agent.run → tool validation → Store.save_turn`。只读工具和待确认需求受 Schema、预算与 epoch 保护。Worker 在独立进程记录模型回执；租约到期用 fence 拦旧执行者。已持久的模型响应可恢复，结果未知待复核。 [调度与背压](docs/lucky-final-technical/14_RATE_LIMITING_AND_BACKPRESSURE.md)

```mermaid
flowchart LR
 C["collect · 输入快照"] --> R["research · 开关 / 按需"]
 R --> D["draft · 结构化候选"]
 D --> V["validate"]
 V -->|待复核或拒绝| X["终止并保留理由"]
 V -->|可供人工决定| A["approval · interrupt"]
 A --> P["显式批准后 publish"]
 P --> N["执行 · 周复盘 · 下一周期"]
```

本地使用 BGE + BM25 + RRF 与可选 CrossEncoder。两个开关配套后可用 38 Chunk 核心语料，并按需调用 Europe PMC，空或失败时回退 PubMed。研究收据和行动证据分别传给 Planner，未核对文献保留 pending。38 Chunk 研究模式已进入冻结版本，14 Chunk 路径保留供旧数据兼容。

## 干净环境启动

要求 Linux、Python 3.11、Node 22、Chromium（浏览器测试）、BGE 公共缓存。安装和合成演示使用单独目录。

```bash
python3.11 -m venv .venv-2
.venv-2/bin/python -m pip install -r requirements-release.lock.txt
.venv-2/bin/python -m pip check
(cd frontend && npm ci --ignore-scripts && npm run build)
.venv-2/bin/python -B scripts/prepare-rag-models.py   # 仅下载固定版本的公共权重
index=$(mktemp -d /tmp/lucky-rc-index-XXXXXX)
LUCKY_SYNTHETIC=1 LUCKY_EVIDENCE_CORE_ENABLED=1 LUCKY_RAG_INDEX_DIR="$index" \
  .venv-2/bin/python -B scripts/build-knowledge.py
instance=$(mktemp -d /tmp/lucky27-protected-qa-XXXXXX)
scripts/lucky-rc-demo "$instance" "$index" 18229
```

在本机打开新合成实例。首次设置路径位于实例自己的 `private/setup-link.txt`。演示工具会注入合成 Planner/Chat，明确标出数据来源，无收费请求。不在已运行实例使用这个脚本。基础回归命令见下方，历史验收口径见 [聚合证据](docs/release-evidence.json)。

```bash
DEEPSEEK_API_KEY= OPENAI_API_KEY= .venv-2/bin/python -B -m pytest
(cd frontend && npm test)
```

## 实验证据

- EvalLab v1 新封存 16 题中，10 个正例 Recall@3 从 50% 到 70%，六个负例均拒答。原开发集 MRR 同时从 .9773 降到 .9659。
- EvalLab v2 的 40 条研究快照可离线重放。历史真实 E2E 合同 8/8，加入领域、日期、时长和槽位为 7/8。指定在线论文锚点 Top-5 未命中，最终收据命中来自本地资料。
- V2.5 20 VU、每格 60 秒 × 3 次，健康写 P95 从 1657 ms 降到 517 ms，错误率从 11.86% 到 0/4470；P50 变慢。V2.4 的短窗写入退化和 V2 研究上下文缩减后费用反增均保留。

[评测与原证据索引](EVALUATION_RESULTS.md) · [EvalLab 复现](evaluation/evallab/README.md) · [简历与追问](INTERVIEW_PROJECT_HIGHLIGHTS.md)

## 边界

适用于单机个人使用和隔离验收。多租户、心率设备、逐 Token 浏览器流、临床结论及自动批准/发布超出范围。MCP、LangChain、多角色和 OpenJudge 是独立实验。科学适用性、真实上游未知结果和旧版在途审批仍需人工处理。

## 发布范围

这是冻结源码 `4e7285c51ada69d59384a7fca89575d945b88977` 的独立快照。仓库只保留公开来源简记、元数据、允许再分发的食品数据、合成样例与脱敏聚合结果。原始研究请求与响应、个人数据和服务目录保持在本机。项目未声明开源许可证。
