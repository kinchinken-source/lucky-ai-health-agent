# V2.7 Evidence Core

这是公开来源的版本化中文笔记，不是13份原文全文。完整清单与Chunk ID见 `manifest.json`；构建数据见 `documents.json`；三篇论文的实际索引元数据见 `paper_metadata.json`。

- 13个来源、38个Chunk：保留V1的3份指南/14块；纳入原先只在Planning证据表中的CDC/NHS四份笔记；补充WHO活动、碳水概述、NHS饮食与3篇系统综述摘要笔记。
- WHO/CDC/NHS来源核对只确认笔记范围，不表示独立医学审核。所有 `human_health_review=pending`。
- 论文PMID 30558493、28698222、34757594通过真实Europe PMC索引核对；只取得摘要，未声称获得论文全文。论文仍 `review_status=pending`、`planning_eligible=false`。
- NHS饮食页标注的下次复审时间已过，限制保留、不得自动进入计划；中文来源笔记不是食品营养成分数据库。
- 既有14块和四个目录用来源ID保持兼容。在线检索不会写入此目录、Chroma或把pending升级为source_note。

## 隔离启用

项目已有Python及固定模型权重需要先准备。以下不读个人数据、不调用模型API；索引必须在新临时目录：

```bash
cd .
export LUCKY_SYNTHETIC=1
export LUCKY_EVIDENCE_CORE_ENABLED=1
export LUCKY_RAG_INDEX_DIR="$(mktemp -d /tmp/lucky-evidence-core-index-XXXXXX)"
.venv-2/bin/python -B scripts/build-knowledge.py
```

服务还需使用独立合成DB及planning/rolling/product开关。个人实例是不可变构建，本轮未部署；当前个人服务仍用原14块。关闭`LUCKY_EVIDENCE_CORE_ENABLED`恢复旧知识库配置，不删除旧索引。

`build_core.py`仅从已提交笔记与保存的公开元数据确定性重建JSON，不自动上网、更不授予专业审核。

## 复现检索对照

将旧代码导出到新临时目录（不含DB/密钥），复制公开旧索引到临时位置；或使用已有不可变旧构建。然后按同一cases运行：

```bash
.venv-2/bin/python -B scripts/evidence/benchmark.py \
  --source /path/to/old-code --index /tmp/copied-public-v1-index \
  --cases "$PWD/evaluation/evidence_v27/cases.json" --output /tmp/evidence-baseline-new
.venv-2/bin/python -B scripts/evidence/benchmark.py \
  --source "$PWD" --index /tmp/new-core-index \
  --cases "$PWD/evaluation/evidence_v27/cases.json" --output /tmp/evidence-expanded-new --expanded --build
```

每个output要求尚不存在；三轮、四方法、相同问句/模型与CPU线程，启动/预热分开记录。旧代码为`614cb5552bf8`，当前代码基线`72096b7`仅多交付文档。结果是同源编写的检索契约评测，人工标签pending，不是独立临床金标。

真实公开API探针：`scripts/evidence/live_probe.py --root <新的/tmp目录> --index <扩展索引>`；聊天传输使用明确标记的Fixture验证路由，PubMed/Europe PMC是真的，DeepSeek调用为0。浏览器配置为`frontend/playwright.evidence-v27.config.ts`，仅回环独立端口；必须设置`LUCKY_EVIDENCE_TEST_ROOT`到有`expanded-index-2`的隔离测试目录。

不能因为来源ID、主题词、直接摘录或自动测试通过，就将具体建议/个人适宜性标为已审核。

当前扩展模式会实际检索正向关键词白名单之外的问题；保留旧版明确的产品范围拒绝规则。默认核心路径使用hybrid_reranker、12候选、3结果，最高重排分数低于0.2时拒答。该分数不表示20%正确概率，不证明逐句引用或医学合理性。新论文核对、个体适宜性和语义蕴含仍为pending。

旧版回归默认保持14块契约，执行完整pytest前应清除Shell里此前export的扩展开关；`tests/test_evidence_v27.py`会在独立测试范围启用它。不要为了让旧测试通过改它们的预期。
