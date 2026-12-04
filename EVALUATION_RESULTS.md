# 评测结果

已有评测以冻结实验原件为证据。干净检出的新验收见 [TEST_ACCEPTANCE](TEST_ACCEPTANCE.md)。

| 实验 | 结果 | 口径 |
| --- | --- | --- |
| EvalLab v1 工具合同 | 57/60 | ScriptedProvider 合同，北京时区合成快照；非真实工具选择泛化 |
| EvalLab v1 新封存 | 10 个正例 Recall@3 .50→.70，6 个负例均正确拒答 | 固定 38 Chunk、配对三轮；开发集 MRR .9773→.9659 |
| EvalLab v2 Live / Replay | 40/40 可重放；收据 Recall@5=.7451；在线指定锚点 Top-5=0 | 17 道有锚点题；真实在线历史，新的 Replay 不联网 |
| EvalLab v2 真实 E2E | 8/8 工作流，7/8 严格任务；0 发布 | 目标错向保留；合法 ID 不能证明医学支持 |
| EvalLab v2 Planner 六对 | 说明性不适用引用 4→0，研究 JSON -9.8%，费用 +5.7% | 多一次修复，过滤仍属实验 |
| Judge | v1 真模型 32 次，v2 真模型 20 次 | Codex/模型评分，独立真人样本 n=0；专业审核 pending |
| V2.4 开发对照 | 20 VU/12 s，健康读成功 RPS 62.04→233.89，健康写 24.62→17.22 | 不同操作结果相反，不能外推到生产 |
| V2.5 健康写 | 20 VU/3×60 s，P95 1657→517 ms，错误 11.86%→0/4470 | 固定种子、硬件、同工作负载；P50 104→353 ms |

归档的大文件保留原处，路径和校验值见 [归档清单](docs/release-evidence.json)。代码挂钩、失败和各实验分母见 [评测证据账本](docs/release-evidence.json) 及 [历史审计](docs/release-evidence.json)。真实模型、原始对话和 trace 不进入 Git。
