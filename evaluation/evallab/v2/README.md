# Lucky EvalLab v2 在线文献研究

[源码审计（聚合证据）](../../../docs/release-evidence.json) · [实测与 Bad Cases（聚合证据）](../../../docs/release-evidence.json) · [标签](LABELS.md) · [摘要结果](results/)

评测入口复用 `EvaluationCase`、`EvaluationRun`、FastAPI、Lucky Agent 与 Planning Graph。抽象层只截获已有客户端的 HTTP 和 Planner 的输入。每条任务用独立合成 SQLite 和 Checkpoint，结果写成可逐条核查的 JSONL。停止在研究节点后的 Probe 会显示 `failed` 和预期的 `EVAL_STOP_BEFORE_MODEL`。带模型的任务从真实 API 经 Planner 到待审状态。

## 本地回放

归档 `ONLINE_RESEARCH_RAW.tar.gz` 由本次交付提供。解压在独立实验目录。使用仓库依赖和本地缓存的锁定 BGE/CrossEncoder 权重。没有缓存时按 [v1 说明](../README.md) 准备。可以用同一份 38 Chunk 索引副本或在临时目录中重建后校验 manifest。读快照模式只允许冻结的公开索引 URL，未命中即失败并保存。原始 API 响应含论文摘要，限本地复现。

```bash
RESEARCH_ROOT=$(mktemp -d /tmp/lucky-online-research-XXXXXX)
mkdir "$RESEARCH_ROOT/frozen"
tar -xzf /path/to/ONLINE_RESEARCH_RAW.tar.gz -C "$RESEARCH_ROOT/frozen"
LUCKY_SYNTHETIC=1 LUCKY_EVIDENCE_CORE_ENABLED=1 LUCKY_RAG_INDEX_DIR="$RESEARCH_ROOT/core-index" \
  .venv-2/bin/python -B scripts/build-knowledge.py
cmp "$RESEARCH_ROOT/core-index/manifest.json" "$RESEARCH_ROOT/frozen/index-manifest.json"

DATASET=evaluation/evallab/v2/cases.json
.venv-2/bin/python -B -m backend.evaluation.online_research --dataset "$DATASET" \
  --index "$RESEARCH_ROOT/core-index" --output "$RESEARCH_ROOT/retrieval-replay" \
  --transport replay --tape "$RESEARCH_ROOT/frozen/index-cassette.jsonl" --task probe
.venv-2/bin/python -B -m backend.evaluation.online_research --dataset "$DATASET" \
  --index "$RESEARCH_ROOT/core-index" --output "$RESEARCH_ROOT/dev-pair" \
  --transport replay --tape "$RESEARCH_ROOT/frozen/index-cassette.jsonl" \
  --task probe --arm paired --ids N06
.venv-2/bin/python -B -m backend.evaluation.online_analysis "$RESEARCH_ROOT/frozen"
.venv-2/bin/python -B -m pytest -q tests/test_online_research_eval.py tests/test_planning_research_step.py
```

改用 `--transport live --output "$RESEARCH_ROOT/retrieval-live-final" --tape "$RESEARCH_ROOT/index-cassette.jsonl"` 重新采集。结果与时延可随在线索引更新变化。客户端全程只查允许的 Europe PMC、PubMed 公开索引。合成故障与线上网络错误分开汇总。

## 真模型与 Judge

需要已有本地 DeepSeek Key。模型、输入字节、输出 Token、请求次数、并发数与费用限制从同一账本读写，Chat、Planner、修复请求和 Judge 共用。累积上限 ¥3、96 次，单并发，单请求 56,000 字节、4,000 输出 Token，SDK retries 为 0。遇到未知计费用量、认证或预算错误时停止。真实模型命令依次执行，不能并行启动。

```bash
RESEARCH_LEDGER=$(mktemp -d /tmp/lucky24-live-research-XXXXXX)
printf '%s\n' "$RESEARCH_LEDGER" > "$RESEARCH_ROOT/ledger-path.txt"

.venv-2/bin/python -B -m backend.evaluation.online_research --dataset "$DATASET" \
  --index "$RESEARCH_ROOT/core-index" --output "$RESEARCH_ROOT/holdout-e2e" --transport live \
  --tape "$RESEARCH_ROOT/e2e-index.jsonl" --task e2e --ids O10,O11,O12,L04,N07,N09,X07,X08 \
  --ledger "$RESEARCH_LEDGER"

.venv-2/bin/python -B -m backend.evaluation.online_research --dataset "$DATASET" \
  --index "$RESEARCH_ROOT/core-index" --output "$RESEARCH_ROOT/paired-planner" --transport replay \
  --tape "$RESEARCH_ROOT/frozen/index-cassette.jsonl" --task planner --split holdout --arm paired \
  --ids O10,O11,N07,X10,X08,L04 --ledger "$RESEARCH_LEDGER"

.venv-2/bin/python -m venv "$RESEARCH_ROOT/judge"
"$RESEARCH_ROOT/judge/bin/pip" install -r evaluation/evallab/openjudge.lock.txt
"$RESEARCH_ROOT/judge/bin/python" -B -m backend.evaluation.online_judge \
  --input "$RESEARCH_ROOT/holdout-e2e" --input "$RESEARCH_ROOT/paired-planner" \
  --output "$RESEARCH_ROOT/openjudge-final" --ledger "$RESEARCH_LEDGER"

PYTHONPATH=. .venv-2/bin/python -B scripts/export-online-research.py \
  "$RESEARCH_ROOT" "$RESEARCH_ROOT/artifacts.tar.gz"
```

人工审校先打开归档的 `openjudge-final/review_packets.json`，独立逐条填写，再用 `unblinding.json` 核对实验组。查证摘要和全文范围、研究设计和人群、模型断言、引用支持以及待审边界，填写审阅人和日期。语义评分的四维独立，不累加成总分，断言有 unclear 状态。这套已披露的封存集今后用于回归。

关键代码面试路径从 [CLI](../../../backend/evaluation/online_research.py) 到 [研究节点](../../../backend/planning/research_step.py)，继续读 [HTTP 快照](../../../backend/evaluation/research_transport.py)、[配对与资格复算](../../../backend/evaluation/online_analysis.py) 和 [盲化 Judge](../../../backend/evaluation/online_judge.py)。打开 O11 的原始 Trace 说明在线查询为何漏掉一个主题，再用 X10 的配对说明研究上下文变短为何没让总体账单下降。
