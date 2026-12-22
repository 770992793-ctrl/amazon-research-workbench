# 亚马逊选品工作台 (Amazon Research Workbench) v3.3.0

本地单机版亚马逊选品与竞品研究工作台，基于零第三方依赖的 Python 3.9+ 标准库与 SQLite 构建，支持**Windows 独立桌面软件（Edge WebView2）**与**本地浏览器**双形态运行。

## 核心特性

### 1. 西柚洞察 + Sorftime MCP 双数据源互补
- **四态自由运行**：未配置任何凭据时默认进入清晰标注的**本地演示模式**；支持单配西柚、单配 Sorftime 或双源互补自动路由。
- **Sorftime 蓝海与深度能力**：
  - 隐赚指数潜力选品（US/UK/DE）、低价商城蓝海类目挖掘（US，自动处理最小货币/0.1星/0.01磅换算）、消费者需求与未满足需求/退货原因分析。
  - 覆盖 14 个亚马逊站点（`UK → GB` 自动映射，西柚不支持的 `JP/AU/IN/AE/SA` 自动分流至 Sorftime；`BR` 已支持双源路由）。
  - **VOC 一键直拉评论**：调用 Sorftime `product_reviews` + `product_customers_say` 自动去重落库并生成痛点矩阵，彻底免去手工复制粘贴。
  - **合规专利草稿检索**：支持关键词查专利（60pt）、专利详情（150pt）与以图搜外观专利（450pt，支持 URL/本地图片 Base64），高价操作强制表单+弹窗双确认，结果严格标为「未过门禁草稿」不自动放行立项。
- **独立双源计费账本**：西柚 `Credits` 与 Sorftime `Points` 分设独立预算上限（`WORKBENCH_MAX_XYDC_CREDITS` / `WORKBENCH_MAX_SORFTIME_POINTS`，默认各 500）、按源串行锁与跨源幂等防重扣。

### 2. 本地 AI CLI 深度分析引擎（零额外 API Key）
无需购买独立 API Key，直接调用本机已安装的官方 AI CLI 复用现有登录额度，并在设置页内置 **Windows / macOS 一键复制安装与登录教程**：
- **腾讯 CodeBuddy CLI（WorkBuddy 同系，默认首选）**：启用 `--tools ""` 禁用 CLI 工具，模型仍可能误读不可信内容。支持标记免费模型 `hy4flash-free`。
- **Google Antigravity CLI (`agy`)** / **OpenAI Codex CLI (`codex`)**：内置**金丝雀（Canary）提示词注入防线自检**，按引擎、程序身份、模型与启动参数分别校验，换模型需重新通过。全走 stdin 管道 + 最小环境变量白名单 + 独立空临时目录 + 超时整棵进程树清理。
- **安全与降级**：报告经脱敏后用固定 DOM 元素和 `textContent` 排版，图片与外链按文本展示，可切换为原文。未装 CLI 可复制提示词。模型列表支持刷新，实际推理或检测可能按所选 CLI 账号计费，发送前请确认数据允许交给该服务。

### 3. 全链路本地选品工具箱
- 盲选筛选与 10 类红线排除门槛、四源表格导入（XLSX/CSV 卖家精灵/Sorftime/ABA/商机探测器，万行秒级入库）、VOC 痛点分析、Decimal 双向精准利润与采购上限反推、合规门禁硬拦截、候选池与历史快照、V2/V3/V4/V5 校验备份与恢复。

---

## 快速启动

### 方式 A：Windows 独立桌面软件版（推荐，免装 Python）
1. 前往本仓库 [Releases](../../releases) 下载 `Amazon-Research-Workbench-v3.3.0-Windows-x64.zip` 并解压到任意可写目录。
2. 双击运行 `AmazonResearchWorkbench.exe`，即可打开独立原生桌面窗口（基于 Windows 自带 Edge WebView2，无黑框命令行）。
3. 桌面版用户业务数据与加密凭据默认保存在 `%LOCALAPPDATA%\AmazonResearchWorkbench\private-data`，升级前请另行备份。窗口和托盘标题均为「亚马逊选品工作台」，托盘可恢复窗口或退出。
4. 当前用户默认安装目录 `%LOCALAPPDATA%\Programs\AmazonResearchWorkbench` 支持在设置里检查新版并确认安装。其他目录请手动升级。自动安装只接受正式版签名清单和对应压缩包。演示模式、烟测与源码运行不下载更新。

### 方式 B：从源码启动（浏览器模式，零第三方依赖）
要求 Python 3.9+（无需 `pip install` 任何依赖）：
```powershell
# Windows 双击 start.bat，或在终端执行：
python -B app.py
# 默认打开 http://127.0.0.1:8766/
```

### 方式 C：自行打包 Windows 桌面软件
在 Python 3.12 虚拟环境中安装 `pyinstaller` 与 `pywebview` 后运行：
```powershell
python build_desktop.py
```
构建产物（含便携目录与 `.zip` 压缩包）默认输出到源码目录外层的 `../release-desktop`，附 `SHA256SUMS.txt`。发行维护者可用 `--sign-key` 指定仓库外与内置公钥匹配的 Ed25519 PEM 文件生成签名清单，需要 `cryptography`。不要将签名材料放进源码或构建输出。

---

## 隐私与安全边界
- 仅监听本机回环地址 `127.0.0.1`，开启 `Host` / `Origin` / `Sec-Fetch-Site` / Session Cookie / `X-CSRF-Token` 全链路校验。
- Windows 下西柚 Token 与 Sorftime Key 分别通过当前用户 **DPAPI** 加密存储在 `private-data/.user_data/`，严禁提交到任何代码仓库。
- 所有外部付费请求采用两阶段「报价 → 人工确认 → 幂等认领」账本机制，遇网络异常绝不静默重发扣费。

## 本地选品与对照

盲选时点击「查看已过滤」可按原因释放或撤销，最多展示 500 条明细。后续分析与监控继续按原流程报价。14 站可离线搜索中英文顶级类目，非美站点仅内置通用检索标签，具体节点需同步或在线搜索。同步每站先报价 20 Points，西柚映射不唯一时须手动在线搜索。

## 自动化验证（离线，零真实扣费）
回归环境另需 Node.js、`cryptography`、Playwright 与本机 Chromium。
```powershell
python -B doctor.py
python -B tests/verify_routes.py
python -B tests/test_core.py
python -B tests/test_service.py
python -B tests/test_updater.py
python -B tests/test_billing_v33.py
python -B tests/check_isolation.py
python -B tests/offline_load.py --rows 10000
node tests/barriers.test.js
python -B tests/cloud_browser.py
python -B tests/test_ui_v31.py
python -B tests/test_ui_v32.py
python -B tests/test_ui_v33.py
python -B tests/release_check.py
```

## License
MIT License — 详见 [LICENSE](LICENSE)。
