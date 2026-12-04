# 测试验收

本轮使用独立候选 Git 根、干净检出、重新安装的 Python 3.11 和前端依赖、合成数据库及独立 Checkpoint。真实模型和实时文献调用均为 0。

| 项目 | 本轮结果 |
| --- | --- |
| Python | `requirements-release.lock.txt` 安装成功，`pip check` 与发布版本锁核对通过 |
| 前端 | `npm ci`、52 项单测、TypeScript/Vite 生产构建通过 |
| 后端 | 第一次 660 通过、2 失败，缺食品来源构建脚本和评测审阅夹具。补入原文件后复跑，完整日志见 `acceptance/backend-final.log` |
| 浏览器 | 17 通过、0 失败、2 跳过。旧 opt-in 计入跳过；受保护完整移动、14 Chunk、38 Chunk 和研究草稿分别实际验收 |
| API/独立 Worker | 受保护应用通过真实 loopback HTTP，演练 7 个队列、重复提交、故障恢复、未知回执和 SQLite 锁场景；业务路径使用合成 Provider |
| 旧版兼容、备份和回滚 | 14/38 Chunk 启动均通过，新图拒绝旧在途并可重新生成；已发布计划正确保留，配对恢复实测通过 |
| 索引 | 14 Chunk 兼容，38 Chunk（13 文档）重建；核心 manifest SHA-256 `434cb6c86e81835036a1a82db8313c725393ef413877bf41cbbf040f953c2343` 和 EvalLab v2 冻结版本相同 |
| EvalLab | v2 40/40 冻结 Replay，无真实 HTTP；v1 工具 CLI 和 BGE 封存 A/B，OpenJudge 独立环境 Mock 样本 7 项完成 |

## 复现入口

从候选根安装锁定环境并完成 README 构建。前端测试通过这一目录的 node_modules 运行。固定端口用于隔离 Playwright，先确认未被其他进程占用。已安装 Chromium 后可使用 `LUCKY_BROWSER_EXECUTABLE` 指定路径。

```bash
DEEPSEEK_API_KEY= OPENAI_API_KEY= .venv-2/bin/python -B -m pytest
(cd frontend && npm test && npm run build)
# 有明确授权使用本地历史合成工件时运行八条旧响应回放及完整性检查
LUCKY_HISTORICAL_EVIDENCE=/path/to/historical-synthetic-evidence \
  DEEPSEEK_API_KEY= OPENAI_API_KEY= .venv-2/bin/python -B -m pytest
DEEPSEEK_API_KEY= OPENAI_API_KEY= LUCKY24_RESULTS_DIR=/tmp/lucky-final-rc-faults \
  .venv-2/bin/python -B -m performance.faults
```

置信与恢复边界按 [部署差距（聚合证据）](docs/release-evidence.json) 复验。完整 Playwright 使用 `playwright.v26-regression.config.ts`、旧三代规划、`playwright.evidence-v27.config.ts`、`playwright.research-planning.config.ts` 与受保护 `playwright.v27.config.ts`。浏览器研究例仅重放原已存合成真模型候选，授权原件外置。最新评测用 [v1](evaluation/evallab/README.md)、[v2](evaluation/evallab/v2/README.md) 命令读取冻结响应。原始失败、验收日志、JSON/JUnit、扫描证据与归档索引保存在独立交付目录 `acceptance/`。
