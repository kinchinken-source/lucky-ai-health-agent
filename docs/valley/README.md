# Lucky Valley 演示与素材

所有截图来自本机独立合成服务。桌面视口为 1440px，手机为 390px。运行了真实 React 界面、FastAPI、独立 Worker 和 38 Chunk 核心索引。模型响应使用显式合成 Provider，文献详情展示已有本地指南的范围和待审状态。

| 画面 | 预览 |
| --- | --- |
| 伙伴小屋 | [桌面首页](media/home.webp) |
| Lucky 聊天 | [查询自己的记录](media/chat.webp) |
| 健康日志 | [已保存的步数、活动和睡眠](media/health.webp) |
| 七日计划 | [待审批草稿和按天排列的任务](media/plan.webp) |
| 文献与证据详情 | [来源人群、支持范围与人工审核状态](media/evidence.webp) |
| 商城 | [像素商品格](media/shop.webp) |
| 旅行地图 | [已启程的虚拟路线](media/travel.webp) |
| 手机 | [390px 首页](media/mobile.webp) |
| 演示 | [实际操作录屏 GIF](media/workflow.gif) |

## 素材来源

- **山谷背景**由内置图像生成工具为本项目制作。提示描述原创 16-bit 田园全景，使用蓝天、远山、河流、石径以及右侧的木屋，前景留出放置可交互宠物的空间。没有提交参考图片或外部游戏素材。WebP 文件位于 `frontend/src/assets/valley/valley.webp`。
- **边牧与标志**直接使用用户提供的[八行六列像素图](assets/lucky-dog-frames.png)。[打包脚本](../../scripts/pack-lucky-dog.mjs)切分原图并去除与边缘相连的浅灰底。项目标志来自原图的坐姿帧，同步用于站内头像、浏览器标签页与 GitHub README。
- **猫咪**由 [像素绘制脚本](../../scripts/draw-valley-sprites.py)在 64×64 网格绘制，每种动作六帧。
- **图标与旅行地图**由项目代码绘制。中文正文使用系统字体。截图与 GIF 由 Playwright 实际画面生成。上述资产未引入第三方素材包或再分发字体；项目未声明开源许可证。

## 浏览器复现

先按[快速开始](../../README.md#快速开始)启动新的合成实例。使用未经设置的实例，测试会完成首次登录、创建合成宠物和健康记录，并推进该实例的合成日期。

```bash
export LUCKY_VALLEY_INSTANCE=/tmp/lucky27-protected-qa-你的合成目录
export LUCKY_VALLEY_URL=http://127.0.0.1:18229
export LUCKY_VALLEY_ARTIFACTS="$(mktemp -d /tmp/lucky-valley-capture-XXXXXX)"
(cd frontend && npx playwright install chromium)
(cd frontend && npx playwright test --config playwright.valley.config.ts)
```

浏览器脚本按实际交互分别捕获桌面和手机画面。使用 Pillow 将指定阶段的 PNG 压缩为 WebP，再按操作顺序编排 GIF。镜头间压缩了填写表单和等待时间。登入页面、数据库、Checkpoint、Playwright 原始日志及私有 URL 均留在本地。

生成文档媒体时使用本机同时覆盖中文和拉丁字母的字体。打包脚本会在生成 GIF 前校验字幕字形。

```bash
.venv-2/bin/python scripts/pack-valley-demo.py "$LUCKY_VALLEY_ARTIFACTS" docs/valley/media --font /path/to/chinese-font.ttf
```

更新用户提供的小狗素材时，先安装前端依赖和本机 Chromium，再执行：

```bash
node scripts/pack-lucky-dog.mjs
cp frontend/src/assets/valley/lucky-mark.png docs/valley/media/logo.png
```
