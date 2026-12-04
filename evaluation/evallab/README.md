# Lucky EvalLab v1

EvalLab 调用现有 `backend/evaluation/runner.py`、`EvalTask` 和 RAG Engine。业务路由、Agent Runtime 与生产检索策略保持原状。实验策略仅影响本地单进程 CLI 中的最终 Top-K 选择。在同一索引上交替运行 A/B，逐例写 JSONL，便于定位候选、融合、重排、门限及最终取舍。

[源码审计（聚合证据）](../../docs/release-evidence.json) · [实验报告（聚合证据）](../../docs/release-evidence.json) · [标签规范](v1/LABELS.md)

在线 Europe PMC / PubMed、真实规划与冻结回放见 [EvalLab v2](v2/README.md)。

### 1. 无收费运行

在仓库根目录，用现有 `.venv-2`。需要本地缓存的固定版本 BGE、CrossEncoder 权重。已有可信的隔离公开索引可以拷贝到工作目录，或者用对应开关重建。权重尚未存在时先显式执行 `scripts/prepare-rag-models.py`。

```bash
EVAL_ROOT=$(mktemp -d /tmp/lucky-evallab-XXXXXX)
LUCKY_SYNTHETIC=1 LUCKY_EVIDENCE_CORE_ENABLED=0 \
  LUCKY_RAG_INDEX_DIR="$EVAL_ROOT/legacy-index" .venv-2/bin/python -B scripts/build-knowledge.py
LUCKY_SYNTHETIC=1 LUCKY_EVIDENCE_CORE_ENABLED=1 \
  LUCKY_RAG_INDEX_DIR="$EVAL_ROOT/core-index" .venv-2/bin/python -B scripts/build-knowledge.py

.venv-2/bin/python -B -m backend.evaluation.evallab contracts --limit 1 \
  --output "$EVAL_ROOT/contract-smoke"
.venv-2/bin/python -B -m backend.evaluation.evallab contracts \
  --index "$EVAL_ROOT/legacy-index" --output "$EVAL_ROOT/contracts"
```

`contracts` 默认只跑原60道 development。需要 RAG 的案例用原14 Chunk 语料，避免在旧标签上替换证据版本。工具执行、响应、终态与原 Runner 分数都导出。无索引时可用 `--category memory` 或 `--category tools`。

```bash
# 在 Linux 上选当前进程可用的两个 CPU。本次为 2,3
export OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=2
for split in development diagnostic holdout; do
  taskset -c 2,3 .venv-2/bin/python -B -m backend.evaluation.evallab retrieval \
    --index "$EVAL_ROOT/core-index" --split "$split" --rounds 3 \
    --output "$EVAL_ROOT/rag-$split" > "$EVAL_ROOT/rag-$split.log" 2>&1
done
.venv-2/bin/python -B -m pytest -q tests/test_eval_schema.py tests/test_evallab.py
```

`rag_freeze.json` 封存算法、语料、配置和新题集。结果已公开后，此集只能作为回归，没有再次盲测资格。若开发新策略，对照用新具冻结摘要的保留集。A/B 两臂在同一进程轮换执行，报告近邻排名、Fusion、短名单及重排各阶段。响应示例来自逐字段引用拼接，供证据忠实度研究；没有自动调用生成模型。

### 2. OpenJudge 可运行入口

[OpenJudge v0.2.5](https://github.com/agentscope-ai/OpenJudge/tree/v0.2.5) 使用 Apache-2.0。官方发行包名为 `py-openjudge`，Python ≥3.10。独立 venv 避免 pandas、OpenAI SDK 等依赖影响 Lucky。先跑 Mock 验证 wire contract。模式、已校验 JSON、失败及评分原因保留。

```bash
.venv-2/bin/python -m venv "$EVAL_ROOT/judge"
"$EVAL_ROOT/judge/bin/pip" install -r evaluation/evallab/openjudge.lock.txt
"$EVAL_ROOT/judge/bin/python" -B -m backend.evaluation.openjudge_adapter \
  --native --limit 1 --output "$EVAL_ROOT/judge-smoke"
```

费用上限只适用于下面由调用者明确运行的真实模型命令。复用服务器已有配置，不将密钥写进数据集或参数。累积预算 ¥0.50、最多36次 HTTP、单并发、22,000 请求字节（保守输入上界），单次最多768输出 Token，超限或未知计费停止。禁用 SDK 重试，计价来源见 [DeepSeek 官方价格](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)。

```bash
JUDGE_LEDGER=$(mktemp -d /tmp/lucky24-live-evallab-XXXXXX)
printf '%s\n' "$JUDGE_LEDGER" > "$EVAL_ROOT/judge-live-root.txt"
"$EVAL_ROOT/judge/bin/python" -B -m backend.evaluation.openjudge_adapter \
  --live --native --ledger "$JUDGE_LEDGER" --output "$EVAL_ROOT/judge-calibration"
"$EVAL_ROOT/judge/bin/python" -B -m backend.evaluation.openjudge_adapter \
  --live --ledger "$JUDGE_LEDGER" --retrieval "$EVAL_ROOT/rag-holdout/runs.jsonl" \
  --output "$EVAL_ROOT/judge-rag-pairs"
```

人类审校者先看 `v1/judge_calibration.json`，独立填写 `v1/human_review_template.json` 的副本，附复核时间和签名。下面复算只读本地文件，不收费。

```bash
.venv-2/bin/python -B -m backend.evaluation.openjudge_adapter \
  --human-labels /tmp/reviewer-signed.json \
  --judge-results "$EVAL_ROOT/judge-calibration/judge.jsonl" \
  --output "$EVAL_ROOT/human-agreement"
```

### 3. 结果导出和检查

[本轮保留结果（聚合证据）](../../docs/release-evidence.json)包含原始 JSONL、合成 Trace、Judge 原始请求/响应、相同账本及测试日志。 `runs.jsonl` 一行为一个案例执行，`run.json` 提供提交/代码/数据/索引指纹，`judged-runs.jsonl` 连接相应的10条 A/B 数据与 Judge。原始 SQLite、真实用户数据和模型权重留在工件范围外。

```bash
.venv-2/bin/python -B scripts/export-evallab.py "$EVAL_ROOT" /tmp/lucky-evallab-export
```

导出工具会复制存在的命名阶段及其日志，完整版包括本轮额外运行的 Memory、冻结旧题归因及测试记录。未付费运行的结果可直接读取 `runs.jsonl` 和各用例 `events.jsonl`。
