# Lucky 健康知识库 v1

版本 `health-v1-20261015`，核对日期 2026-10-15。14 个中文摘要段落，覆盖一般饮食、身体活动、睡眠习惯。不是医学知识全库，不用于诊断、处方、疾病治疗或个人营养素计算。

## 来源与核验

| 文档 | 机构、原文日期 | 段落/章节 | 原始来源 |
|---|---|---|---|
| Healthy diet | WHO，2026-01-26 | Overview；Carbohydrates；Sugars；Salt/sodium and potassium | https://www.who.int/news-room/fact-sheets/detail/healthy-diet |
| Physical activity | WHO 欧洲区域办事处，2021-09-01 | 定义；Adults aged 18–64；Older adults aged 65+ | https://www.who.int/europe/news-room/fact-sheets/item/physical-activity |
| About Sleep | CDC，2024-05-15 | Getting enough sleep；What to do；Sleep quality；Management | https://www.cdc.gov/sleep/about/index.html |

本轮通过浏览工具逐段核对原始机构页面，原文标题和日期均可核验。服务器直接下载 CDC 页面成功；WHO 直接下载受到 HTTP 限制，但浏览工具可读取其完整相关章节。抓取结果保留在 `artifacts/phase4/sources/verification.json`，不把失败的抓取标为成功。

中国营养学会候选页面访问超时，本版本没有收录其未完整核对的内容；后续可补来源后增加新版本。没有使用教学项目的六条游戏规则作为健康证据。

`documents.json` 是有来源的中文改写摘要，不是原指南全文，也不冒充官方中文译本。每一段有稳定文档 ID、段落 ID、原文章节定位、原始 URL、发布日期与核对日期。数值保留适用年龄、周期和单位。解释“分钟不是游戏步数”属于产品单位边界，不能解释为 WHO 的游戏建议。

来源核对和评测标注由 Codex 完成；**尚未经过独立人工或临床专家复核**。评测文件明确标记 human_review=pending，不宣称有人类专家背书。供人工复核的 36 个问题、参考答案与来源映射位于 `evaluation/phase4_cases.json`。

## 加载、清洗与版本管理

`backend/rag/corpus.py` 加载已审核摘要，移除脚本/样式/标签、规范空白，按章节分块，每块最多380字符，不跨章节。当前摘要都在限制内，因此14段对应14块；没有把原网页导航、广告或任意用户上传文本自动导入知识库。

索引清单保存语料 SHA256、知识库版本、模型 ID 与固定 revision、分块参数、块数与 collection。这里的摘要校验用于防止索引与源码版本错配，不涉及旧数据批量哈希。聊天检索核对清单，不符合时明确返回不可用。

文档更新：新建 `knowledge/v2`，修改版本、collection 和 index_dir，重新来源核对、构建与评测。旧版本目录/索引保留。不要原地覆盖既有语料后继续使用旧索引。来源网页变动不会自动改写已经保存的聊天引用；聊天保存当时的片段与版本。

索引在新工程 `data/knowledge/`，不读取或修改教学项目 Chroma。模型使用固定 revision、本地 CPU、关闭远程自定义代码；下载是显式准备步骤，聊天时离线加载。Chroma 遥测关闭。

## 复现

在项目根目录：

```bash
.venv/bin/python -m pip install -r requirements.lock.txt
.venv/bin/python scripts/prepare-rag-models.py
.venv/bin/python scripts/build-knowledge.py
.venv/bin/python scripts/evaluate-rag.py
```

重排方式在 `config/rag.yaml` 中设为 `none` 或 `cross_encoder`。候选8块、返回3块、余弦相似度最低0.45在首轮评测前固定；分数不是答案正确概率。重排模型缺失或异常时不悄悄假称重排成功，明确返回知识不可用。知识库就绪检查 `/api/knowledge/status` 只检查索引清单，实际模型能否运行以检索测试为准。
