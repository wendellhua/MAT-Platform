# MAT-Platform

移动端智能 UI 自动化测试平台。在 Windows 上接入多台 Android 真机与模拟器，完成**自动探索建模、用例生成、确定性回放、受控 AI 自愈、缺陷归集与质量报告**。

[![Python](https://img.shields.io/badge/Python-3.12-3776AB)](https://www.python.org/)
[![Vue](https://img.shields.io/badge/Vue-3-42b883)](https://vuejs.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.4.3-009688)](https://fastapi.tiangolo.com/)
[![Platform](https://img.shields.io/badge/Windows%20%2B%20Android-local--first-0f172a)](#安装与部署)

AI 负责探索和可疑步骤的判定，回归回放默认不调用模型。规则决定用例结论、质量分和发版风险；模型只给出建议，不能静默改写正式用例。

<p align="center">
  <img src="docs/images/login.png" alt="MAT-Platform 登录页" width="100%">
</p>

截图来自本机真实运行。发布图里的模型服务地址和 Worker 主机名已替换成示例值，避免带出内网端点。

## 目录

- [平台能力](#平台能力)
- [安装与部署](#安装与部署)
- [使用说明](#使用说明)
- [架构与技术方案](#架构与技术方案)
- [本地验证](#本地验证)

## 平台能力

控制台按五条业务线组织：工作台、执行与智能、测试资产、质量与洞察、AI 与系统。业务数据按项目隔离；设备、Worker 和模型供应商在平台内共享，任务通过设备租约避免抢占。

### 总览工作台

登录后先看当前项目还没收口的事项：待确认缺陷、待复核自愈、探索人工接管、待审草稿。同一页给出在线设备、Worker 心跳、近 7 次回归的质量分，以及 AI 调用次数和费用。

<p align="center">
  <img src="docs/images/overview.png" alt="总览工作台" width="100%">
</p>

### 智能建模

选择设备、被测包和可选测试意图后，Worker 按页遍历应用，把页面收成状态图。首次进入新页面才请求探索模型；页内后续点击按计划执行，不再重复消耗 Token。登录、验证码或安全键盘卡住时，任务停在人工接管，远控处理完可以继续。已结束的会话可以按原配置重试。

<p align="center">
  <img src="docs/images/explore.png" alt="智能建模实时监控" width="100%">
  <br>
  <em>一次 QQ 探索：36 个页面、67 步、5 个缺陷，以及 Explorer 实时日志。</em>
</p>

状态图支持连通分量体检、孤岛高亮、重复节点合并和手工补边。确认路径后，可以一键生成全部分支用例，相同路径再次生成时只做增量。

<p align="center">
  <img src="docs/images/explore-graph.png" alt="页面状态图" width="100%">
</p>

草稿至少包含一条断言才能采纳为正式用例。采纳前可以预览、编辑、试跑，并回看步骤日志和截图。

<p align="center">
  <img src="docs/images/explore-drafts.png" alt="用例草稿池" width="100%">
</p>

### 任务计划与排查

回归任务把同一套用例分发到多台设备，单设备按 FIFO 排队。执行中取消时，当前用例和尚未开始的用例记为 `SKIPPED`，不计入失败。定时计划使用 Cron。

<p align="center">
  <img src="docs/images/tasks.png" alt="任务计划" width="100%">
</p>

任务详情给出质量分、有效通过率、P0 缺陷和模型费用。点开一条用例进入三栏排查：步骤时间轴、动作前后截图、时间窗日志与控件树。自愈命中的新定位器必须人工确认后才会写入用例新版本，通过状态记为 `HEALED_PASS`。

<p align="center">
  <img src="docs/images/task-detail.png" alt="任务质量结果" width="100%">
</p>

<p align="center">
  <img src="docs/images/task-inspect.png" alt="三栏步骤排查" width="100%">
</p>

### 设备中心

Worker 启动后自动发现本机 `adb` 设备，完成截图、控件树和输入注入自检。设备状态为 `IDLE`、`BUSY`、`DEBUGGING`、`ERROR`、`OFFLINE`。空闲设备可以远控点击、滑动和输入；被任务占用时只保留只读画面。iOS 与 HarmonyOS NEXT 在界面上留有入口，当前版本只执行 Android。

<p align="center">
  <img src="docs/images/devices.png" alt="设备中心" width="100%">
</p>

### 应用中心

被测包有三种来源：上传 APK、填写远程 URL、使用设备上已安装的应用。平台只读取清单和图标，记录包名、版本、ABI、权限和 SHA256；相同指纹不重复入库。安装策略支持卸载重装、覆盖安装和仅启动。常见安装失败会转成中文原因，并在授权弹窗场景下重试。

<p align="center">
  <img src="docs/images/apps.png" alt="应用中心" width="100%">
</p>

### 用例中心

用例以 MobileDSL 保存。编辑器左侧是步骤表单，右侧是 YAML，两边同步；源码不合法时不会覆盖表单。套件、参数化数据集、动态账号池、白名单账号和固定验证码也在这里维护。账号密码加密存储，多设备执行时按标签领取空闲账号。

<p align="center">
  <img src="docs/images/cases.png" alt="用例中心" width="100%">
</p>

<p align="center">
  <img src="docs/images/case-editor.png" alt="用例双栏编辑器" width="100%">
</p>

### Bug 缺陷池

每步执行后先做本地检测：崩溃、ANR、内容区白屏、异常文案、长时间加载、界面无变化。同一指纹的缺陷合并计数。确认、误报和忽略规则都可以从列表进入，忽略规则会挡住后续相同指纹的上报。

<p align="center">
  <img src="docs/images/bugs.png" alt="Bug 缺陷池" width="100%">
</p>

### 报告与推送

回归结束时按规则冻结一版质量报告，包含评分、发版风险、归因和用例结果。人工复核或改判之后，可以手动再生成新版本，旧快照保留。报告可导出离线 HTML、Markdown 和 JSON。Webhook 与邮件按任务完成、失败、低通过率、P0 和人工接管触发，失败后按 10 秒、30 秒、90 秒重试。

<p align="center">
  <img src="docs/images/reports.png" alt="测试报告" width="100%">
</p>

### AI 模型与成本

模型供应商走 OpenAI 兼容接口，密钥只留在 Server。接入后可以测试连通性，再用坐标校准台核对点击换算。四个 Agent 各自配置主模型和备用模型：`EXPLORER`、`CODE_HEALING`、`SMART_VERIFIER`、`DIAGNOSTICIAN`。主模型失败时切换备用。调用日志记录 Token、耗时和费用，并受项目内的单任务调用上限约束。

<p align="center">
  <img src="docs/images/models.png" alt="模型供应商与连通性" width="100%">
</p>

<p align="center">
  <img src="docs/images/models-agents.png" alt="四 Agent 路由" width="100%">
</p>

### 平台设置与 CI

每个项目单独配置自愈开关、L2 视觉确认、置信度门槛、高危词和产物保留天数。CI 令牌在这里签发，明文只显示一次。流水线用该令牌触发指定套件，不必登录控制台。

<p align="center">
  <img src="docs/images/settings.png" alt="平台设置" width="100%">
</p>

## 安装与部署

当前交付形态是一台 Windows 控制面，加上一个或多个执行 Worker。默认使用 SQLite 和本地磁盘，不需要单独安装 PostgreSQL、Redis 或对象存储。

### 环境要求

| 组件 | 要求 |
| :--- | :--- |
| 操作系统 | Windows 10/11 x64。Worker 也可以跑在能访问 Server 的另一台 Windows 主机上 |
| Python | 3.12 x64，使用 [uv](https://docs.astral.sh/uv/) 安装依赖 |
| Node.js | 22+，用于构建或开发前端 |
| Android | platform-tools 中的 `adb`。被测设备开启 USB 调试，Android 7.0 及以上 |
| 可选 | `aapt2`，用于解析 APK 清单。未配置时走内置 AXML 兜底解析 |

### 配置

```powershell
cd MAT-Platform
Copy-Item .env.example .env
```

至少修改这三项：

| 变量 | 作用 |
| :--- | :--- |
| `AA_SECRET_KEY` | 会话签名，以及账号、模型密钥的加密 |
| `AA_ADMIN_PASSWORD` | 首启创建的管理员密码 |
| `AA_WORKER_TOKEN` | Server 与全部 Worker 共享的接入令牌 |

其余项见 `.env.example`。数据库默认是 `./data/mat_platform.db`，截图、APK 和报告在 `./data`。这两个位置都已忽略，不要提交 `.env` 或 `data/`。

### 开发模式

```powershell
uv sync --python 3.12 --all-packages --dev
Set-Location web
npm install
Set-Location ..
.\scripts\dev.ps1
```

`dev.ps1` 会分别拉起 Server（`127.0.0.1:8000`）、Worker 和 Vite（`127.0.0.1:5173`）。浏览器打开 `http://127.0.0.1:5173`，使用 `.env` 中的管理员账号登录。前端通过 Vite 把 `/api` 和 `/ws` 代理到 Server。

### 单端口运行

适合把控制台交给同网段的人使用。

```powershell
Set-Location web
npm run build
Set-Location ..
.\scripts\start-server.ps1
.\scripts\start-worker.ps1
```

`web/dist` 存在时，Server 直接托管前端。只打开 `http://127.0.0.1:8000`。若通知和报告里的链接要给其他机器打开，把 `AA_PUBLIC_BASE_URL` 设成这台 Server 的实际地址。

### 接入多个 Worker

Server 只运行一份。每台插着手机或运行着模拟器的主机运行自己的 Worker。Worker 不监听端口，主动连到 Server 的 `/ws/worker`。

1. 在控制面主机完成上面的 Server 启动，并确认 `8000` 端口能被 Worker 主机访问。
2. 在每台执行主机安装 Python 3.12、uv 和 `adb`，拉下同一份代码并执行 `uv sync --python 3.12 --all-packages`。
3. 为该主机准备 `.env`，至少包含：

```powershell
AA_SERVER_URL=http://192.168.1.10:8000
AA_WORKER_TOKEN=<与 Server 完全相同的令牌>
AA_WORKER_NAME=win-lab-02
AA_ADB_PATH=C:\Android\platform-tools\adb.exe
```

`AA_WORKER_NAME` 在每台机器上必须不同。留空时会使用 `win-<主机名>`。`AA_ADB_PATH` 留空则从 `PATH` 查找 `adb`。

4. 在该主机执行 `adb devices`，确认只看到要由这台 Worker 管理的设备。同一台设备不要同时交给两个 Worker。
5. 启动：

```powershell
uv run --package mat-worker python -m mat_worker.main
```

6. 回到控制台的设备中心。每台在线主机会出现一张 Worker 卡片，下面挂着它发现的设备。创任务时可以从任意 Worker 的空闲设备里选择，Server 按设备加锁并排队。

Worker 掉线后会退避重连。设备租约在心跳中断后释放，避免手机一直停在 `BUSY`。视觉识别在 Worker 进程内限流，默认最多 2 路 OCR，避免多台设备同时做模板匹配时拖住心跳。

## 使用说明

下面是一条从空项目到可重复回归的路径。设备池和模型是全局的，用例、探索、任务、缺陷和报告属于当前项目。

1. 登录后看总览底部的 Worker 计数。设备中心出现 `ONLINE` 和 `IDLE` 后再往下走。新设备先做一次自检。
2. 在应用中心上传 APK，或在发起探索时选择「设备已装应用」。
3. 在「AI 模型与成本」接入一个 OpenAI 兼容的视觉模型，先点连通性，再为四个 Agent 选择主模型。没有模型时，确定性回放和本地缺陷检测仍然可用，探索规划和自愈不可用。
4. 打开智能建模。选择设备、安装策略、步数上限，以及可选的测试意图、动态账号和固定验证码。需要登录的应用会从账号池取空闲账号。
5. 探索结束后，在状态图检查孤岛和重复页面，再一键生成用例。草稿试跑通过并带有断言后，批量采纳到用例中心。
6. 在用例中心把用例放进套件。需要多账号并发时，给账号打上同一标签，任务会按标签领取。
7. 在任务计划创建回归，勾选一套设备和这个套件。执行过程中可以打开详情，对失败或自愈步骤做三栏排查。
8. 任务完成后查看报告。需要流水线触发时，到「平台设置与 CI」签发令牌，然后：

```bash
curl -X POST "http://127.0.0.1:8000/api/v1/ci/trigger" \
  -H "X-API-Token: $MAT_CI_TOKEN" \
  -H "Content-Type: application/json" \
  -d "{\"suite_id\":\"<suite-id>\",\"package_id\":\"<package-id>\",\"device_ids\":[\"<device-id>\"],\"install_strategy\":\"UPGRADE_INSTALL\",\"wait\":false}"
```

`wait=false` 立即返回 `task_id`。之后轮询 `GET /api/v1/ci/tasks/{task_id}`。`wait=true` 最多阻塞约 55 秒，完成则返回摘要，未完成返回 `202`。令牌可按项目吊销。

定时回归在任务计划的 Cron 页配置，时区和启停都在该页。

## 架构与技术方案

系统分成三块进程：

- **Web**：Vue 3 控制台。开发时由 Vite 提供，生产构建后由 Server 托管。
- **Server**：FastAPI 单进程。负责任务编排、项目数据、模型密钥、报告和实时推送。
- **Worker**：每台设备主机一个进程。负责 adb、控件树、探索循环、回归执行和本地视觉。

```mermaid
flowchart LR
  Web[Vue 控制台] <-- HTTP / WebSocket --> Server[Server :8000]
  CI[CI 与 Cron] --> Server
  Server <-- OpenAI 兼容协议 --> LLM[视觉模型]
  Server <-- WebSocket + HTTP --> W1[Worker A]
  Server <-- WebSocket + HTTP --> W2[Worker B]
  W1 <-- adb --> D1[真机 / 模拟器]
  W2 <-- adb --> D2[真机 / 模拟器]
```

执行时 Server 固化用例版本、展开数据集、锁定设备和账号，再把作业发给设备所在的 Worker。Worker 在设备线程里跑步骤，主协程只维持心跳和上传。常规步骤按五级定位：控件属性、OCR、图像模板、坐标，最后才是受门禁限制的 AI 自愈。自愈要求置信度默认不低于 0.80，并经过高危词拦截。智能断言低置信度直接失败，结果不缓存。

| 层次 | 选择 | 原因 |
| :--- | :--- | :--- |
| 前端 | Vue 3、TypeScript、Element Plus、Pinia、Vue Flow、ECharts | 状态图、双栏编辑和三栏排查都在一个控制台里 |
| 控制面 | Python 3.12、FastAPI、Pydantic v2、SQLAlchemy 2、Alembic | 与 Android 自动化和视觉库同语言，接口模型与 DSL 共用 |
| 存储 | SQLite WAL + 本地文件 | 单机不用另外部署数据库和对象存储，存储接口预留了迁移位 |
| 执行面 | uiautomator2、adbutils | 不引入 Appium 或 JVM。日志走 adb socket，不为每条日志拉起进程 |
| 本地视觉 | RapidOCR、OpenCV、自研页面指纹 | 页面是否看过、OCR 和模板匹配都不依赖外网 |
| 模型 | httpx 实现的轻量网关 | 统一处理多图输入、主备切换、超时和计费，Worker 不接触密钥 |
| 安全 | JWT、bcrypt、AES-256-GCM | 管理员会话、账号保险箱和模型密钥分开处理 |

仓库分四个代码包：

```text
MAT-Platform/
├── server/          控制面：API、调度、报告、模型网关
├── worker/          执行面：设备线程、探索、定位、L1 检测
├── shared/          Server 与 Worker 共用的 DSL、指纹、评分和协议
├── web/             Vue 控制台
├── demo-app/        带故障注入开关的 Android 验收应用
├── docs/design/     需求、模块、架构、数据库和 API 设计
├── docs/images/     本文档使用的界面截图
├── tests/           不依赖真机和模型的引擎与接口测试
└── scripts/         Windows 启动脚本
```

更完整的模块边界、表结构和接口见 `docs/design/`。其中 `02.整体架构设计.md` 记录了选型时明确不引入的组件，包括独立 Redis、Appium，以及会解析完整 DEX 的 APK 工具。

## 本地验证

不连接设备和模型时：

```powershell
uv run ruff check .
uv run ruff format --check .
uv run pytest -m "not device and not llm"
Set-Location web
npm run typecheck
npm run lint
npm run build
```

真机和在线模型另有两组标记：`uv run pytest -m device`、`uv run pytest -m llm`。

## 说明

项目代码使用 [MIT License](./LICENSE)。第三方组件和许可见 `THIRD_PARTY_NOTICES`。
