# 独立验收记录 · 电商智能售后

[实机视频](../showcase/demo.mp4) · [浏览器交互练习](https://zhh0218.github.io/retail-service-agent/) · [服务接口](api.md) · [重跑方法](learn.md) · [持续集成](https://github.com/zhh0218/retail-service-agent/actions)

## 当前版本的本地复验

完整模型结果见[分组实验与失败记录](experiments.md)。本轮在 Windows、Python 3.12、本机 llama.cpp 和隔离的 VeADK、τ² 环境复跑。浏览器使用独立无头 Edge 上下文。[Linux 持续集成记录](https://github.com/zhh0218/retail-service-agent/actions/runs/51124854417)覆盖离线测试、浏览器回归和容器启动。模型实验在本机单独完成。

|检查|实测|
|---|---|
|`python -m pytest`|126 项通过。覆盖原 20 题、额外内存和组合条件、模型冲突、计划恢复、资源上限、试点切换、快照恢复等|
|[真实 HTTP](../eval/acceptance_http.py)|核验、归属、改口、过期报价、缺货、余额、并发重试和重启均通过|
|[两进程 HTTP](../eval/shared_http.py)|两个服务监听不同端口，共用临时库。第二会话改口后第一会话旧版本返回 409。12 路并发产生 1 张有效申请与 11 次回执重放。两服务退出后，第三会话仍可读同一回执|
|[本地网页](../eval/web.cjs)|1366 与 390 像素宽度，离线与 Qwen 四组均通过。覆盖组合约束阻断、刷新、证据、撤回、更新清单、提交、重试、重置和进入共享模式。模型组另测暂停、刷新、恢复、单步和连续查询|
|[静态回放](../eval/static_web.cjs)|两种宽度均完成真实记录逐步回放、错误提议、未知要求拦截、重置、改口与重复确认，页面不请求模型|
|[模型对照](../eval/results/transactions/)|39 条 × 两轮 × 五个配置，错误可确认 0，未确认写入 0。业务匹配数及规则补全见实验报告|
|[真实用户模拟](../eval/results/free-tau.json)|官方编排、用户模拟、零售工具和数据库评估。完成 7/10，数据库一致 9/10，写入后不一致 0。保留失败和中间版本|
|[私网试点](pilot.md)|两份 Compose 配置解析通过。固定地址的请求映射至本机真实模型，完成受控切换，验证备份与在新文件中恢复。未启动云端容器|

### 重跑命令

以下命令在仓库根目录运行。主环境已安装 `requirements-dev.txt`。无本机模型时可跳过最后两条。浏览器脚本仅为测试所需，不影响前端启动。Windows 默认使用标准路径的 Edge。Linux 持续集成通过 `BROWSER_EXE` 指定运行器预装的 Google Chrome，Playwright 负责驱动浏览器。

```powershell
.\.venv\Scripts\python -m pytest
.\.venv\Scripts\python -m eval.acceptance_http
.\.venv\Scripts\python -m eval.shared_http
.\.venv\Scripts\python -m eval.validate_reports
npm.cmd install --prefix .data/ui --no-save --ignore-scripts playwright-core@1.58.2
.\.venv\Scripts\python -m eval.web
$env:NODE_PATH=(Resolve-Path .data/ui/node_modules).Path
$env:BROWSER_EXE="C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
node eval/static_web.cjs
.\.venv\Scripts\python -m eval.web --local
.\.venv\Scripts\python -m eval.pilot_switch
```

截图保存在 `var/web`。浏览器和两进程测试各自启动临时 API，自动选择本机空闲端口，避免重用刚关闭的端口或占用试点服务的端口。浏览器测试也可用 `--port` 指定端口。模型评测启动方式与隔离依赖见[实验说明](experiments.md)。

## 早期干净副本基线

Windows x64、Python 3.12、FastAPI、SQLite、浏览器。把 Git 索引中待发布的文件单独导出到新目录，重新准备虚拟环境。没有复制原工作区的 .data、数据库、模型权重或虚拟环境。用 `.\start.cmd test` 验证测试与独立进程。另用本机 llama.cpp 和 Qwen3-1.7B 验证推理。

## 业务检查

|场景|核查方法|观察结果|
|---|---|---|
|干净副本|在新目录安装依赖并跑 pytest|32 个测试通过|
|身份与归属|未核验就要求报价、换成其他订单号|均拒绝，HTTP 403|
|正常报价|真实 HTTP 请求追加电脑再撤掉|4205 → 4255 → 4205 美分，申请 0 行|
|过期与未确认|拿上一版确认、传 confirmed=false|409 与 422，未登记申请|
|严格规格|只接受 8 bar|不可提交，未自动替换|
|库存与余额|报价后改变条件再确认|两次均被拒绝，申请 0 行|
|并发测试|12 个同时到达的相同版本确认请求|12 份相同回执，exchanges 表仅 1 行，trace 中有 11 次重放|
|重启|停止服务后指向相同临时库再次启动|重新读到相同回执|
|浏览器操作|核验、改口、重新加入、确认、重复点击、记录|已录制真实页面，未连接真实订单系统|

[独立 HTTP 检查代码](../eval/acceptance_http.py) 直接打开临时 SQLite 查有效申请与回放次数。成功后清理临时库。确认前仍会写入会话与审计数据。“零写入”只指没有新增换货业务申请。12 路并发测试验证同一会话同一代次的正确性，不代表生产吞吐量。

## 早期三类模型与评测证据

- **本地直接推理**　[五轮输入](../eval/local_model.py) 逐轮验证模型确实被调用、金额、支付条件和零提交。另用浏览器跑真实前后端与本地 Qwen 联调，完成从咖啡机到两件再撤回的三轮。[实验细节](local-model.md)。
- **VeADK 工具调用**　[当时样本](../eval/results/before-single-call/veadk-local.json) 有 6/7 条参数匹配，保留 1 条冲突提议被拦截。另有 [当时的三轮调用与回执](../eval/results/before-single-call/veadk-flow.json)，模型输入 4,769 词元，输出 85 词元，登记一次、重试一次。只计算外部模型 API 支出时为零。
- **τ²-Bench 脚本回放**　[实验报告](../eval/report.md) 从 8 条开发题与 8 条回归题分别统计。同类换货完成 2/2、2/3，未确认写入和重复写入均为 0。余额不足时暂停，不能把正确暂停当成换货完成。没有运行全部官方自由对话任务。

## 交付边界

本地服务可以改代码、重测、重启。GitHub Pages 独立运行浏览器沙盘，不提供在线数据库或推理服务。原始数据来源见 [样本说明](../fixtures/README.md)。本机已校验 Compose 配置，容器任务结果见 Actions。方舟、AgentKit Runtime、真实支付、客服坐席与生产订单服务没有开通或连接。云端准备、监控和回退步骤见 [实现说明](implementation.md)。
