# 可重复的合成数据

版本 `lucky-synthetic-v1`。development seed5101、2026-01-01起；validation seed9173、2025-05-01起。每份100天、500轮问答、25会话，不含真实用户资料。时间序列有相关性、周末、趋势、连续压力区间和缺失，三次修订单独记录。每轮合成标记，助手是明确的占位文本，不是模型输出。

```bash
cd .
.venv/bin/python -m datasets.synthetic.generate
# 只创建新的隔离库；已有目标时拒绝覆盖
.venv/bin/python scripts/seed-synthetic.py --split development
.venv/bin/python scripts/seed-synthetic.py --split validation
# 在临时库评测，不调用模型
.venv/bin/python scripts/evaluate-memory.py
```

生成命令覆盖本目录同版本JSON，固定种子得到同一内容；改变逻辑应升级版本并保留评测版本说明。导入只接受固定 split，不接收任意DB路径；现有数据库受到保护。输出在 `artifacts/phase5a/synthetic-{split}/`。每个库99条健康行（首日全缺失不造记录）、1000条消息、8条记忆行、3条旅行事件，另有synthetic_manifest。

`action=review_and_approve/delete` 由导入器模拟用户管理操作，不是自动授权上线保存。故事是自述；实际旅行由Service在第76日启动，不能用故事冒充业务抵达事件。人工审核状态看 `evaluation/phase5a/human_review.json`，不得把模板标签当成独立质量证据。

运行历史合成库时固定时钟到末日：开发2026-04-10，验证2025-08-08，否则截至今天偏好可能已过期，这是真实TTL行为。仅 `LUCKY_SYNTHETIC=1` 可以设置 `LUCKY_SYNTHETIC_DATE`；正式时间不受影响。独立服务运行示例见根README。不要把这些记录导入正式data目录或教学库。
