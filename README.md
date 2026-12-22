# 电商智能售后 Agent

[打开在线交互演示](https://zhh0218.github.io/retail-service-agent/) · [观看本地实机录屏](https://zhh0218.github.io/retail-service-agent/demo.mp4) · [构建与部署](https://github.com/zhh0218/retail-service-agent/actions)

> 在线沙盘提供三段可逐步查看的本机 Qwen 查询记录和独立的浏览器练习。实时推理、暂停恢复、跨会话与数据库验证请运行本地源码。

**回环售后 · 个人项目 01**　｜　Python · FastAPI · SQLite · VeADK · τ²-Bench

[在线沙盘](https://zhh0218.github.io/retail-service-agent/) · [看演示录屏](showcase/demo.mp4) · [动手学习](docs/learn.md) · [面试实验](docs/workshop.md) · [失败与成本报告](docs/experiments.md) · [私网试点](docs/pilot.md) · [接口示例](docs/api.md) · [技术实现](docs/implementation.md) · [本地模型](docs/local-model.md) · [独立验收](docs/acceptance.md) · [面试训练](docs/interview.md) · [修改与发布](docs/update.md)

> 顾客先说「咖啡机想换 8 bar，没有就看 9、7。」随后补充「电脑也换成最便宜的 i7 或更高，用礼品卡。」看到报价又说「电脑先不换了。」

模拟商城规定每张订单只能申请一次换货。客服如果在第一轮就提交，后来增加的商品将无法一起办理。如果顾客改口后仍能按旧清单提交，就会换错商品。这个项目把**收集偏好、只读报价、明确确认、一次登记**分开，让客服主管能直接核对清单、差价和写入记录。

本项目使用公开模拟数据，已在本地运行后端、模型工具与评测脚本。GitHub Pages 提供交互练习与实机视频，后端未部署到公有云。演示没有接入真实商城、扣款、发货或联系人工客服。

## 这次升级验证了什么

|要验证的问题|怎样现场核对|
|---|---|
|模型把 i9 误提为 i7 怎么办|打开「查看字段依据」，对照顾客原话、旧值、提议与采纳值。规格冲突暂停整单，重新报价和表单覆盖都不能绕过|
|缺货和改口时会发生什么|启用本机模型后选「模型逐步查询」。查完 8 bar 缺货才查获准的 9 bar。暂停后刷新、恢复，再改口，原计划和预览失效|
|两台设备能否各提一份申请|在新会话选择「共享订单」。两进程、两会话、12 路并发实测只登记 1 份，另 11 次拿到同一回执，服务重启后第三个会话仍可读|
|可否直接替换现有规则|已知中文回归每轮规则 39/39，Qwen 直连和 VeADK 各 35/39。查询循环增加可观察性和恢复能力，未提高通过数，默认保留固定流程|

[完整实验](docs/experiments.md)分开报告模型提议正确性、业务状态、提供方异常、额外追问、P50/P95 和已知词元。本机 Qwen 作为 τ² 模拟顾客完成 10 次自由对话，7 次达到本项目完成标准。加入范围澄清后，写入后数据库不一致次数从 2 降至 0。客服端为受限英文适配器，未运行完整官方排名评测。

## 在本机启动

**Windows** 双击仓库根目录的 [start.cmd](start.cmd)，看到启动提示后访问 [本地换货工作台](http://127.0.0.1:8011/)。推荐使用 Python 3.12 或 uv。首次安装依赖需要联网，之后默认演示可离线运行，无需模型和密钥。按 Ctrl+C 停止。

手动启动时，在本仓库根目录执行下面的命令。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m uvicorn retail.api:app --host 127.0.0.1 --port 8011 --no-access-log
```

macOS 或 Linux 使用 `python3.12 -m venv .venv`，后两行的解释器替换为 `.venv/bin/python`。已有 Docker 时可运行 `docker compose up --build`，同样访问 8011。SQLite 数据保存在命名卷中，使用 `docker compose down` 停止。在线沙盘由 GitHub Pages 发布，静态回放只演示交互。也可以直接打开 [showcase/index.html](showcase/index.html)。核验数据库和并发请使用本地服务。

## 两分钟验收

页面已填好模拟顾客 Ivan Hernandez 和邮编 92133，点击「核验并查单」。订单含五件商品，本次只办理咖啡机和笔记本电脑。可以点快捷语句，也可以自己输入。

|操作|页面应显示|订单写入|
|---|---|---:|
|点击「换咖啡机」|1.5 L 胶囊款保留，8 bar 无匹配，顺延至 9 bar，补 42.05 美元|0|
|点击「升级笔记本」|两件合计补 42.55 美元，礼品卡余额 85.00 美元|0|
|点击「电脑先不换了」|只剩咖啡机，补 42.05 美元，之前的预览版本失效|0|
|再次加上电脑，点击「确认换货」，在弹窗核对并提交|两行新旧商品，同一张申请回执，订单变为 `exchange requested`|1|
|关闭回执，点击「重复提交测试」，刷新页面|申请编号不变，记录中出现一次重试|仍为 1|

**再试一次失败路径。** 重置演示后选择「两件一起换」，在页面下方点击「商品缺货」或「余额不足」，再确认提交。系统应停止办理，原订单仍为 `delivered`。顾客可重新报价、明确改用信用卡，或转人工。重置只还原当前演示副本。

**核对意愿冲突。** 两件预览后输入「电脑内存要 64GB，改信用卡」。右侧应显示暂停，原礼品卡仍保留，输入「重新报价」也不能确认。查看字段证据，按「核对并撤回」明确撤回本轮改动，重新报价后才能再次核对。仍坚持内存条件时选择转人工。共享订单不支持重置，反复演练请选择隔离沙盘。

**运行模型查询。** 启动[本机模型](docs/local-model.md)后执行 `.\start.cmd local`，核验后在流程下拉框选择「模型逐步查询」，输入「咖啡机找8 bar，没有就看9、7，用礼品卡」。可逐步查看候选工具、参数和返回状态。模型没有写权限，报价完成仍需人工核对并单独确认。

### 报价如何复算

|商品|原价（美元）|新价（美元）|差价（美元）|选择依据|
|---|---:|---:|---:|---|
|咖啡机|2,866.37|2,908.42|42.05|匹配同产品、同容量、同类型的可售规格，按压力偏好依次选择|
|笔记本|2,291.87|2,292.37|0.50|在可售的 i7、i9 中选最低价|
|合计|5,158.24|5,200.79|**42.55**|礼品卡足够，只登记申请，余额不变|

金额计算采用整数美分。浏览器和模型都不能指定新商品编号或补款金额。身份、订单归属、库存、付款方式、版本和合计由后端核对。对话里说「确认」只会收到操作提示，最终授权来自带版本的确认按钮或 API。

## 运行检查

```powershell
.\start.cmd test
```

也可以按下面的命令分别运行。前四项使用本地服务和存档，后两项首次运行需要固定版本的公开数据。

```powershell
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe eval/acceptance_http.py
.\.venv\Scripts\python.exe -m eval.shared_http
.\.venv\Scripts\python.exe -m eval.validate_reports
.\.venv\Scripts\python.exe eval/check.py
.\.venv\Scripts\python.exe scripts/extract_demo.py --check
```

|实测路径|结果与限制|
|---|---|
|本地服务与浏览器|已验证核验、改口、表单换卡、缺货拦截、提交与刷新。12 次并发确认只写入一次，重启后回执可读|
|本机 Qwen3-1.7B + VeADK|[7 条工具参数测试](eval/veadk-local.json) 中 6 条精确匹配，1 条复杂改口未得到有效工具提议。[三轮联调记录](eval/veadk-flow.json) 中真实工具调用 3 次，模拟申请 1 次，重试 1 次|
|τ²-Bench 零售环境|[16 条脚本回放](eval/report.md) 使用官方零售工具和数据库裁判。同品类换货题开发组完成 2/2，回归组 2/3。其余 11 题单列，未确认和重复写入均为 0。没有运行官方自由对话全量基准|
|自由模拟与真实工具|[10 次自由对话](eval/results/free-tau.json)覆盖 5 个任务、每题 2 个种子。任务 58 两次都通过，任务 70 和 105 仍有失败|
|私网试点|[默认离线](compose.pilot.yaml)与[可选隔离模型](compose.pilot-model.yaml)配置通过校验。应用实际完成离线、内部模型、离线切换。没有开通云环境|
|方舟与 AgentKit Runtime|提供可选的模型地址、VeADK 工具入口和[云端试运行方案](docs/implementation.md#云端试运行方案)。本次没有调用付费接口或开通云资源|

要切换模型，先按[本地模型说明](docs/local-model.md)启动 llama.cpp，再执行 `.\start.cmd local`。需要试用其他 OpenAI 兼容端点时看 [POST /test 示例](docs/api.md)。VeADK 和 τ²-Bench 使用独立虚拟环境，[复现实验步骤](docs/implementation.md)列出各自的命令。

## 代码与依据

- [字段核对](retail/grounding.py)、[工具选择](retail/planner_model.py)、[持久查询与预算](retail/planning.py)、[只读工具](retail/read_tools.py)分别控制哪些条件可信、下一步能查什么和什么时候必须停止。
- [服务与交易](retail/service.py)负责清单状态变更，[选品和计价](retail/pricing.py)负责产品内匹配，[持久化](retail/store.py)负责并发与回执。网页使用原生 HTML、CSS 和 JavaScript，无需 Node 构建。
- [模拟数据及许可](fixtures/README.md)来自 [Sierra Research τ²-Bench 零售场景](https://github.com/sierra-research/tau2-bench/tree/9daa383b5fe51615248e320759c86a9e100ba5fa/data/tau2/domains/retail)，遵循其[换货规则](https://github.com/sierra-research/tau2-bench/blob/9daa383b5fe51615248e320759c86a9e100ba5fa/data/tau2/domains/retail/policy.md)。题号、参考动作和预期金额留在离线评测与测试中。
- [VeADK 工具服务](integrations/veadk_service.py)参考[字节跳动 AgentKit 客服样例](https://github.com/bytedance/agentkit-samples/tree/15b9d8aa2f7b49dfbf5f4473410f9f64c4f48648/python/02-use-cases/customer_support)的工具调用方式，独立实现换货偏好提取，不使用样例的报修、云记忆与知识库初始化。
- 退货退款、取消订单、修改地址与物流查询超出首版办理范围。模拟身份核验只适合本机教学，禁止向演示应用输入真实客户资料。
