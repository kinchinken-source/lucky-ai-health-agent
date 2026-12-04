# 简历与面试的可核验表述

## 五项可写成果

1. **自研 Agent 与调用边界。** 将 React Chat、FastAPI、可恢复 SQLite 写入、Pydantic Tool Calling、Memory epoch 和元数据 Trace 连成闭环。合成工具合同 57/60，能沿 Trace 解释三个证据不足失败。主文件 `backend/agent/runtime.py` 与 `backend/api/app.py`。
2. **LangGraph 计划生命周期。** 实现七日草稿、Schema 校验、人工审批、业务回执和独立 Checkpoint。Worker 和计划操作用不同的持久状态；演示人工审批后如何执行与复盘。隔离移动浏览器已经跑通。主文件 `backend/planning/workflow.py`、`backend/planning/rolling.py`。
3. **SQLite 与持久 Worker 的正确性。** 状态表、租约、Fence、Provider Journal 和幂等回执。故障 7/7，已记录响应可重放，结果未知留待处理。V25 20 VU、3×60s 健康写 P95 1657→517ms，11.86%→0/4470，说明 P50 的代价与主机条件。主文件 `backend/tasks/provider.py` 与 `backend/database/writers.py`。
4. **Hybrid RAG 的错误归因。** 用 BGE/BM25/RRF/交叉编码重排和有固定指纹的 38 Chunk 索引，在 10 个正例的新封存集上 Recall@3 50%→70%，六个负例均拒答；同时查明开发集 MRR 略降。主文件 `backend/rag/engine.py`、`backend/evaluation/retrieval_ab.py`。
5. **在线研究与可重复评测。** 40 条 live/frozen replay 一致，真实封存 8 条合同 8/8、严格代理 7/8；6 对 Planner 实验将被排除来源说明性引用从4降0，上下文 -9.8%，费用 +5.7%。有完整原始 JSONL 和分维 Judge。主文件 `backend/planning/research_step.py`、`backend/evaluation/online_research.py`、`backend/evaluation/online_judge.py`。

## 五个会被问到的技术弱点

| 追问 | 答法及可展示证据 |
| --- | --- |
| 这是不是多用户生产系统 | `users.id=1`、所有者会话和 loopback 可证明单机个人运行。用 `/proc`、systemd 和清单完整性说明，V25 压测不是生产租户证明 |
| 你的 Agent 准确率 100% 怎么来的 | 60 条包含脚本决定的工具动作，真实早期资料六例仅八次工具；现代真模型另报 7/8 严格合同，仍有没答核心比较问题。来源是两个不同账本 |
| RAG 有在线搜索，为什么论文没命中 | 固定英文词表丢了第二主题，小 Relevant 池不能穷尽权威论文。回放用来复现；资格、语义、审批是不同指标。展示 O11 和 X10 |
| 防重能否保证供应商只扣一次 | 不能控制上游提交点。已回执可重用；网络中断后 unknown 要求核对。业务以 fence、幂等键和回执防重复。拿本轮 SIGKILL 证据逐步讲 |
| 为什么性能优化没有直接上线 | 工作树和正式冻结目录分离，RAG 两开关、索引和在途 CP 要一起验证。P50 变慢、费用多一次修复；阶段实验不足以决定默认值 |

**演示次序。** 从受保护页面开始，手工写一笔合成观测，打开已有语料说明，确认七日计划草稿，暂停在人工决定并展示恢复。然后用一条真实研究 Bad Case 讲清 API、候选、资格、草稿和发布四层，最后拿压测与付费账本说明质量和成本如何计算。

可以陈述可运行个人产品、合成回归、受控并发、经核对的 A/B 原样本成绩。不要夸大成公网多租户服务、临床决策系统、专家审校、通用真实 Agent 成功率、在线检索质量已解决，或把 OpenJudge、MCP 和多 Agent 对照称为个人版产品主路径。 [完整追踪（聚合证据）](docs/release-evidence.json) · [评测和优化（聚合证据）](docs/release-evidence.json)
