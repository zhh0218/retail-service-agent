# 实现、复现与验证边界

[返回项目首页](../README.md) · [HTTP 请求示例](api.md) · [离线评测报告](../eval/report.md) · [真实本机工具记录](../eval/veadk-flow.json)

## 1. 从业务约束推导实现

[Sierra 零售策略](https://github.com/sierra-research/tau2-bench/blob/9daa383b5fe51615248e320759c86a9e100ba5fa/data/tau2/domains/retail/policy.md)限定已签收订单只能申请一次换货，同一产品内可挑另一种有货规格，必须先核验顾客、列明变更并获得明确确认。若采用礼品卡，余额要覆盖差价。[RetailTools](https://github.com/sierra-research/tau2-bench/blob/9daa383b5fe51615248e320759c86a9e100ba5fa/src/tau2/domains/retail/tools.py)的换货动作只登记申请与差价，不实际扣减礼品卡。这里保持一致。

如果一个系统只会逐件调工具，找到咖啡机就提交，笔记本会被排除在本次换货之外。因此先把多轮对话累积成一份可撤回的偏好，再用一个确认请求登记整张清单。系统有三个独立层次的成功条件。

|层次|如何验收|不能证明什么|
|---|---|---|
|识别需求|检查模型或离线规则得出的偏好增量|不能证明新商品存在或差价正确|
|选择与计价|从原单和可售 SKU 复算每行、总额、付款可行性|不能证明用户授权提交|
|交易结果|数据库只有一个有效申请，改口后旧版本失效，重复确认返回原回执|不能证明已收款、退款或完成仓储履约|

## 2. 组件与数据流

```mermaid
flowchart LR
    U[浏览器 / HTTP 客户端] --> F[FastAPI]
    F --> D{解析渠道}
    D --> R[本地规则]
    D --> O[OpenAI 兼容接口]
    D --> V[独立 VeADK 服务]
    V --> T[propose_preferences]
    R --> E[校验偏好增量]
    O --> E
    T --> E
    E --> G{字段证据与待处理条件}
    G -->|冲突| X[暂停或人工处理]
    G -->|固定| P[选品与计价]
    G -->|逐步| L[模型选一步]
    L --> K[只读工具]
    K -->|返回结果| L
    K -->|报价| P
    C[裁剪后的零售数据] --> P
    P --> S[(SQLite 快照与轨迹)]
    U -->|版本和明确确认| A[复核并申请]
    A --> P
    A --> S
    subgraph 评测环境
      Q[固定英文脚本] --> H[ExchangeAgent]
      M[本机 Qwen 用户模拟器] --> N[官方编排器]
      N --> Y[FreeExchangeAgent]
      Y --> H
      H -->|单个 ToolCall| B[官方零售环境]
      B -->|ToolMessage| H
      B --> J[独立数据库裁判]
    end
```

主服务只读取 [fixtures/demo.json](../fixtures/demo.json)。[提取脚本](../scripts/extract_demo.py)只读离线商城数据库，保留一笔已签收订单的五件原商品、两种产品的全部候选规格和必要身份字段。可以通过 [数据说明](../fixtures/README.md)核对来源和许可。主服务镜像不复制评测题、标准动作、模型权重或开发缓存。

[API 层](../retail/api.py)校验请求体并协调解析。[偏好模型](../retail/dialogue.py)限制字段、枚举、压力数量和数值范围。用户说“电脑先不换了”，本轮只需要 `remove_laptop=true`。其余偏好由服务端合并。文字中存在不支持的条件时会要求澄清或标记人工协助。规则模式只覆盖一组常见中文表达，可通过编辑表单精确输入。

两种编辑方式的语义不同。聊天的 `/message` 合并本轮增量，`/preview` 按表单整体替换偏好。清空商品会使旧版本失效。只有 `/confirm` 可以登记换货。VeADK 工具只提出候选偏好。可选模型规划器按只读工具的返回值选下一步。模型没有登记申请权限。

### 逐字段核对与持久暂停

[grounding.py](../retail/grounding.py)先从原话独立提取商品去留、CPU 下限、压力顺序和付款方式。每个关键字段保存原文片段、旧值、提议合并值、独立核对值和最终值。`review.proposal` 保留增量对象，便于区分“没有提”与“明确移除”。`evidence` 按字段保存最近采纳的依据，`reviews` 保留最近 20 轮，`trace` 保留请求事件。文本只适用公开模拟订单，生产环境需要对原话脱敏并限制留存时间。

模型可能返回结构正确的错误结果，例如把 i9 写成 i7。合并值与原文冲突时，整轮保持原值，旧预览和进行中的计划失效。没有冲突且规则已完整识别全部必填修改时，允许用规则补全模型漏项，记录 `rule_recovery`。模型参数无法解析、硬条件超出能力或表达歧义时，写入带标识的 `blocks`。重复报价只会沿用已有阻断。模型可用时先用一个短事务清空旧报价并保存已识别的风险，再到事务外请求模型，返回时检查 revision。失败的旧版本确认会留审计记录，不会让正在核对的新要求丢失。

容量通过 NFKC 统一全角数字，按十进制升或毫升与订单原容量比较。无法无歧义核算的中文数量、换材质、内存、预算、指定数量、拆分支付等条件优先暂停。规则词表有覆盖边界，不能保证对任意自然语言零误判。完整清空、转人工、撤回未采纳要求是三种不同动作。`/resolve` 需要当前版本、全部阻断标识和显式确认，清除阻断后不自动报价，顾客应重新表达想保留的改动。转人工只记录模拟状态。

### 模型如何执行只读查询

[规划器](../retail/planning.py)使用 [DecisionModel](../retail/planner_model.py) 进行单步决策。模型看到已核对偏好、简化的上一步结果和本步可以选择的操作。原始订单号、支付标识、顾客姓名和商品编号不出现在规划提示里。模型通过 JSON Schema 选择一种操作，服务端仍检查返回值，参数由可信快照生成。配置 `RETAIL_PLANNER_URL` 时独立指定模型服务，否则直连模式复用提取端点。VeADK 模式只负责提取，规划需要显式设置本机兼容端点。

|可选操作|后端绑定的输入|真实查询输出及后续限制|
|---|---|---|
|order|已核验订单编号|签收状态与原商品编号。未完成前不能查询商品|
|payment|当前卡种|卡标识和可用余额。与查订单的先后可变|
|coffee|原商品与当前允许的压力|只查一个压力。缺货时仅允许偏好列表中的下一个候选|
|laptop|原商品与 CPU 下限|符合条件的最低价 SKU、商品规格和差额，或没有匹配|
|alternatives|排除当前卡种|余额不足时查看可询问的其他卡种，不能自动改卡|
|quote|已查到的 SKU、差额、付款编号|按原偏好独立重算，校验上述输入，生成可确认报价或追问|
|handoff|无法唯一定位商品的原因|结束自动查询，保留待人工标记|

[工具实现](../retail/read_tools.py)复用同一候选选择与计价函数。查完的单项操作从候选中移除。首选无货会改变下一轮可查的参数。多个操作都可执行时，由模型选先后，有时合法集合只剩一种。即使模型直接输出 confirm，服务端也只会记录非法选择，模型工具表没有写操作。

每次调用前先领取持久化租约，预扣本次最大等待时间。推理不持数据库锁。返回后按 run_id、版本、租约标识再次确认归属，再执行一次本地只读工具。每步保存输入、结果、可选集合、词元、重试、模型与工具耗时。默认每份计划限制 **12 步、14 次模型请求、1 次自动重试、单次 8 秒、累计 45 秒**，并限制每次最多生成 32 词元。这些上限只针对规划阶段，初始提取单独配置超时。等待顾客时不消耗推理预算。网络超时是 socket 等待上限，迟到决定不再被采纳，无法保证远端计算同步终止。

暂停撤销当前租约，僵死进程留下的租约可在超时宽限 1 秒后恢复。中断时保留已预扣的预算，恢复不会重置调用数。改口、更新表单或中途模拟环境变化都会作废计划。预算耗尽只能重新发起或转人工。报价后仍须单独 `POST /confirm`。共享模式只在同一主机、同一份 SQLite 文件内保证一致性，未验证网络文件系统或多主机一致性。

## 3. 计价与确认

[pricing.py](../retail/pricing.py)不依赖模型或数据库连接，既能在本地读取模拟商品，也能处理评测工具返回的商品字典。候选集合只来自原商品对应的 product_id，排除本身、不可售项和本轮模拟缺货项。

- 咖啡机先比较原容量和类型，再按压力在偏好数组中的位置排序。同一优先级按价格、商品编号稳定排序。任务样本中没有符合条件的 8 bar，9 bar 存在，7 bar 只在前两者都不能选时考虑。
- 笔记本先解析处理器等级，再对符合最低等级的可售规格按价格、商品编号排序。原单价格来自下单快照，候选价来自当前商品表。即使旧规格已经停售，也能正确复算。
- 价格通过 `Decimal(str(price))` 转为整数美分。超出两位小数的值会被拒绝。总差价等于各行新价减旧价之和。负差价显示为应退。展示层只做格式化，写入订单时保留与上游兼容的美元字段。
- 请求两件而只找到一件时，页面可以展示已匹配小计，同时 `can_confirm=false`。由顾客决定删除缺货商品或调整条件。余额不足时不能自动改用信用卡。顾客明确换卡后，生成新版本，重新确认。

|事件|对已有预览的影响|订单可能发生的变化|
|---|---|---|
|未核验、核验失败、订单归属不符|拒绝请求，错误响应不附带订单|无|
|修改、撤回、澄清、转人工|递增版本，清除旧预览，必要时生成新预览|无|
|仅输入“确认提交”|提示使用确认按钮|无|
|模拟缺货或余额不足|暂时保留界面所见旧报价，在提交时检查变化|无|
|确认过期版本、存在未解决条件|返回 409，拒绝提交|无|
|确认时复算与旧清单不同|提交被拒绝，旧预览被撤销，需要再次报价|无|
|确认有效且复核一致|同一事务写入两组新旧商品及回执|一次，从 delivered 到 exchange requested|
|重复确认同一成功版本|返回已保存的 receipt，另记 retry|无新增|
|演示重置|版本继续递增，演示代次加一，保留已核验身份|新副本恢复初始值，历史回执保留|

### 事务与并发

[Store.change](../retail/store.py)打开单独的 SQLite 连接，使用 `BEGIN IMMEDIATE` 后读取最新快照。确认请求只允许携带正整数版本和严格布尔值 true，不能上传商品列表、金额或付款编号。事务内的 [confirm](../retail/service.py)按以下顺序执行。

1. 校验已核验身份、订单归属。若当前代次已有同版本回执，直接返回，避免重试时被“已提交”状态误拒绝。
2. 要求状态仍为 delivered，预览仍存在且可提交，版本匹配。按最新商品和付款数据重新计算整份预览。
3. 复算变化时记录失败，撤销旧预览并保存提示。这个分支会写入会话轨迹，订单和申请表保持不变。客户端读取 409 响应中的 state 刷新画面。
4. 复算一致时登记申请，持久化同一张回执、订单快照和本次事件。未处理异常会回滚事务。申请表的复合主键提供第二道防重复约束。

|表|核心字段|用途|
|---|---|---|
|sessions|id、snapshot|恢复对话、订单、偏好和当前预览，保留最近 60 条消息及操作供网页展示|
|exchanges|session_id、generation、order_id、request_id、receipt|前三列组成主键，request_id 唯一。原始对应关系留在回执的 lines 中|
|shared_orders|tenant、customer、order_id、snapshot|三列复合主键。已核验的共享会话只保留指向该订单的绑定|
|shared_receipts|tenant、customer、order_id、request_id|同一业务键只能关联一个申请请求号|
|trace|request_id、session_id、generation、event|逐次记录渠道、耗时、结果、是否重试、是否产生有效写入及可得模型用量|

`writes` 指当前演示代次内有效的换货申请数。读报价时会保存会话和日志。重置会创建一个新的模拟代次，不会取消真实订单。默认 `sandbox` 以会话隔离，重置只影响该会话。`shared` 使用服务端商户名 `RETAIL_TENANT`、核验后的顾客编号和订单号，跨会话读取同一个版本、对话和回执。会话只有在核验成功后才绑定订单，重置返回 409。并发确认在同一写事务下记录 exchanges、shared_receipts、订单快照与 trace。浏览器用 sessionStorage 保存会话编号，刷新可恢复，关闭标签后再次打开通常会得到新会话。需要跨进程复核时，用同一个会话路径读取原 SQLite 文件。

模型调用在事务外进行。调用前读取 revision，收到结果后在事务里比较最新 revision，期间若有更新就返回 409 concurrent。这样模型响应慢时不会长期占用数据库写锁，也不会把迟到的结果覆盖到新清单上。显式确认和改口并发时按成功进入事务的先后顺序生效。不能依靠未处理完成的改口撤销已经提交的申请。

## 4. 主服务复现与排错

从项目根目录运行 [README 的启动命令](../README.md#在本机启动)。Windows 也可以直接双击 start.cmd。默认监听本机 8011。环境变量按启动时的值读取，修改后重启。

|变量|作用|
|---|---|
|RETAIL_DB|覆盖 SQLite 路径，默认 var/retail.sqlite3。做实验建议分库|
|RETAIL_TENANT|共享业务订单的商户命名空间，默认 demo-store，由后端设置|
|RETAIL_PLANNER_URL、RETAIL_PLANNER_MODEL、RETAIL_PLANNER_KEY|可选只读决策端点、别名和认证。普通直连模式默认复用提取端点。只在需要时提供密钥|
|RETAIL_PILOT、RETAIL_PILOT_MODEL|试点显式设为 1。推理选项仅支持 offline 或 llama，忽略普通的模型地址和密钥|
|RETAIL_OPENAI_BASE_URL、RETAIL_OPENAI_MODEL|直连兼容模型的基础地址或完整地址、模型 ID|
|RETAIL_OPENAI_API_KEY|仅在服务需要时设置。启动本机模型无需真实凭据|
|RETAIL_VEADK_URL|指向下节的独立工具服务，不能同时指定直连模型|
|RETAIL_MODEL_TIMEOUT|解析请求超时，默认 60 秒，首次加载慢时可改为 120|
|RETAIL_JSON_MODE|直连默认请求 JSON 对象，如果服务不支持则可改为 0|

初次安装依赖后，默认操作全程离线。用 `GET /health` 确认 mode，再用 [POST /test](api.md#本机-llamacpp-或其他-chat-completions-服务)检查解析。健康检查不向模型发请求。模型模式下探针会调用配置的端点，不创建订单会话。生产环境应收紧或关闭该入口。接口文档也可直接读取本地 `/openapi.json`。

- **422** 表示请求格式不合法。检查字段、数字类型和 confirmed，避免传字符串。
- **403** 表示身份未通过、会话尚未核验或订单不属于本次办理范围。
- **409** 表示状态冲突。检查 code 和最新 state。changed、stale 需要核对新预览，closed 只能读取回执。不要自动替换版本重试交易。
- **502** 在探针上表示上游模型调用失败或返回的变更不符合约束。聊天路径会暂停确认、记录 provider_error，仍可使用手动表单。模型没有响应时不会伪称已识别成功。
- 浏览器显示全新会话时先确认端口、SQLite 文件路径及标签页是否改变。切换项目版本时可指定新的数据库文件，避免误读旧结构。
## 5. 模型与工具调用

### 为什么分环境

[AgentKit 客服样例的依赖](https://github.com/bytedance/agentkit-samples/blob/15b9d8aa2f7b49dfbf5f4473410f9f64c4f48648/python/02-use-cases/customer_support/requirements.txt)固定 LiteLLM 1.83.14，[所用 τ²-Bench 版本](https://github.com/sierra-research/tau2-bench/blob/9daa383b5fe51615248e320759c86a9e100ba5fa/pyproject.toml)要求 LiteLLM 至少 1.80.15 且低于 1.82.7。项目将服务、SDK、基准拆成三套环境，避免强行覆盖依赖。验证环境均为 Windows 上的 Python 3.12.13。主服务只需 [requirements.txt](../requirements.txt)，测试再装 [requirements-dev.txt](../requirements-dev.txt)。直接依赖有版本约束，未冻结全部平台相关的传递依赖。

|环境|实测入口|边界|
|---|---|---|
|.venv|retail.api:app、retail.local:app、pytest|离线规则或 HTTP 客户端，不安装两个重型 SDK|
|.venv-ve|integrations.veadk_service:app|VeADK 1.0.10、Google ADK 2.2.0、LiteLLM 1.83.14|
|.venv-tau|eval.run_tau|τ²-Bench 2.0.0 指定提交、LiteLLM 1.82.6|

### 先验证 SDK 与工具协议

以下示例使用 uv。保持当前工作目录在仓库根，避免在已激活的其他项目环境安装。

```powershell
uv venv --python 3.12 .venv-ve
uv pip install --python .venv-ve -r integrations/requirements-veadk.txt
.\.venv-ve\Scripts\python.exe -m scripts.smoke_veadk
```

[协议测试](../scripts/smoke_veadk.py)用本机 HTTP 替身驱动真实 VeADK Agent、Runner 与 LiteLLM，检查工具名、参数和请求次数。新版要求调用一个工具并跳过工具执行后的文字总结。替身的用量是人为给出的测试值，不能用于报价。测试限制 Python socket 的非本机连接，不读取云账号密钥。

### 再验证真实本地模型

先按[本地模型说明](local-model.md)启动支持工具调用的 llama.cpp，地址为 `http://127.0.0.1:18183/v1`，模型别名为 `local-qwen`。不要将测试地址替换为云端。客户端只设置虚构占位值 local。安装好 .venv 和 .venv-ve 后运行以下命令。

```powershell
.\.venv-ve\Scripts\python.exe -m eval.veadk_local
.\.venv\Scripts\python.exe -m eval.veadk_flow
```

第一条通过 TestClient 调用真实工具服务，把 7 条输入逐条发给本机模型，写入 var/veadk-local.json。脚本要求前三条核心表达正确，同时报告所有用例的精确匹配数。第二条短暂启动独立 SDK 进程，主服务 TestClient 经真实 HTTP 连接该进程，使用临时 SQLite，自动检查三轮报价、一次模拟确认与一次重试，写入 var/veadk-flow.json。两条均不改变开发数据库。不要以 Python 优化模式运行断言测试。

联调过程保留了三次实验的结果，便于追溯失败。旧结果保留当时的接口表现，当前代码复现最后一轮。输入包含提示词示例及其相近表达，样本量很小，只用于调试。

|阶段|实测|结论|
|---|---|---|
|[单字符串工具参数](../eval/veadk-initial.json)|0/4|模型没有给出唯一有效的提案。一次把整段上下文连同 text、preferences 塞回工具，校验失败|
|[改成具名字段](../eval/veadk-typed.json)|3/4|用 min_cpu、pressures、payment、remove_laptop 等具名参数后，三个基础输入通过。复合改口仍同时出现 explain 与移除动作|
|[增加冲突校验并扩充用例](../eval/veadk-local.json)|6/7|混合请求“我先不换咖啡机，电脑照旧换便宜的i7”仍被误解，工具服务返回 502，未产生唯一有效提议。先核实并明确撤回这轮未采纳的请求，再分轮输入或使用清单表单。没有把拦截记作识别成功|

[整条链路的实测记录](../eval/veadk-flow.json)来自本机 Qwen3-1.7B。三轮分别报出 4205、4255、4205 美分，随后提交最后一版。共 3 次模型响应、3 次工具调用、1 次有效写入和 1 次重复确认。三轮 model_ms 约为 5658、265 和 251 毫秒，模型总输入 2461 词元，输出 79 词元。首轮包含服务首次导入和 SDK 初始化。这些是一次运行的观测值，不能当作线上延迟承诺。

### 以 VeADK 模式打开工作台

两个终端都从项目根目录启动，先确保本机模型可用。若 8011 已有离线服务，可将第二个终端的端口改为 8012。

```powershell
# 终端一，仅连接本机模型
$env:MODEL_AGENT_API_BASE = 'http://127.0.0.1:18183/v1'
$env:MODEL_AGENT_NAME = 'local-qwen'
$env:MODEL_AGENT_API_KEY = 'local'
$env:LITELLM_LOCAL_MODEL_COST_MAP = 'True'
$env:OTEL_SDK_DISABLED = 'true'
.\.venv-ve\Scripts\python.exe -m uvicorn integrations.veadk_service:app --host 127.0.0.1 --port 8111 --no-access-log
```

```powershell
# 终端二，主服务单独建库
Remove-Item Env:RETAIL_OPENAI_BASE_URL -ErrorAction SilentlyContinue
$env:RETAIL_VEADK_URL = 'http://127.0.0.1:8111'
$env:RETAIL_VEADK_MODEL = 'local-qwen'
$env:RETAIL_PLANNER_URL = 'http://127.0.0.1:18183/v1'
$env:RETAIL_PLANNER_MODEL = 'local-qwen'
$env:RETAIL_MODEL_TIMEOUT = '120'
$env:RETAIL_DB = 'var/veadk.sqlite3'
.\.venv\Scripts\python.exe -m uvicorn retail.api:app --host 127.0.0.1 --port 8011 --no-access-log
```

服务端向 `/interpret` 提交顾客本轮原话、偏好和需要补问的字段，用 X-Request-ID 关联请求。不会主动传送整单、支付标识或评测参考。用户自行输入的原文可能包含敏感信息，因此演示只用模拟话术。服务由接收的偏好中保留待补问品类作为提示，历史数值由主服务合并。每个请求独立创建 Runner，要求 `tool_choice=required`、`skip_summarization=True`，允许最多一次模型调用，必须产生且只产生一个通过结构校验的 `propose_preferences`。模型自由文本不能替代工具结果。若要修改模型行为，直连模式调整 [provider.py](../retail/provider.py) 的示例，VeADK 模式调整 [veadk_service.py](../integrations/veadk_service.py) 的工具描述、参数和指令。先跑协议测试，再跑真实小样本。

## 6. 复现 τ²-Bench 脚本实验

```powershell
.\.venv\Scripts\python.exe eval/check.py
.\.venv\Scripts\python.exe scripts/extract_demo.py --check
.\.venv\Scripts\python.exe scripts/fetch_tau2.py
uv venv --python 3.12 .venv-tau
uv pip install --python .venv-tau -e .data/tau2
$env:PYTHONUTF8 = '1'
.\.venv-tau\Scripts\python.exe -m eval.run_tau
```

首次需要下载上游固定提交的源码归档和依赖，后续可以断网复跑。脚本只展开指定目录，校验零售数据库、任务、规则、工具和 pyproject 的 SHA-256。使用 editable 安装以便上游根据源码位置定位 data。若本机设置过 TAU2_DATA_DIR，请在专用终端清除覆盖，确保读取当前项目的 .data/tau2/data。默认报告位于 var/eval，传 `--out eval` 才会覆盖仓库中记录的 [report.md](../eval/report.md) 和 [results.json](../eval/results.json)。

1. [check.py](../eval/check.py)读取题号和参考动作，核验 8 条开发题及 8 条回归题都在 retail_50 中，两组不重叠，且示例 SKU 与差价可复算。这项校验不产生模型分数。
2. [scenarios.json](../eval/scenarios.json)人工改写公开的用户情境，代表受控英文对话。每次创建全新的官方零售环境。仅把当前顾客话语或上一条工具返回交给 [ExchangeAgent](../integrations/tau_agent.py)。它继承 [HalfDuplexAgent](https://github.com/sierra-research/tau2-bench/blob/9daa383b5fe51615248e320759c86a9e100ba5fa/src/tau2/agent/base_agent.py)，每步发出一条回复或一个调用，工具由环境的 get_response 执行。该适配器没有读取项目题库、参考动作或 SQLite 的路径。
3. 适配器先查邮箱或姓名邮编，再核对订单归属与商品。收到明确 yes 后重新调用查询工具，逐项比较报价。用户改口时撤销之前待确认方案。咖啡机和笔记本复用主服务的候选选择与差价函数。[扩展匹配](../integrations/english.py)只为评测增加水瓶、台灯、头盔和相同水壶的有限表达，未把这些能力标成中文网页的功能。
4. [run_tau.py](../eval/run_tau.py)在轨迹结束之后才让 [EnvironmentEvaluator](https://github.com/sierra-research/tau2-bench/blob/9daa383b5fe51615248e320759c86a9e100ba5fa/src/tau2/evaluator/evaluator_env.py)在隔离副本重放参考与预测轨迹并比较数据库。裁判回放不计入被测会话写入次数。单独核对换货是否发生、是否已有明确确认、是否重复、要求告知的金额是否出现在回复中。
5. 16 题中只有 5 题的参考操作包含同品类换货，开发组完成 2/2，回归组 2/3。全组数据库一致分别为 3/8、4/8。10 次转人工，另有一次拒绝跨品类换货。有效申请 4 次，未确认写入 0 次，重复写入 0 次。回归题 105 余额不足，直接复核参考操作也触发 Insufficient gift card balance，数据库一致仍判未办理。详见[失败说明](../eval/report.md)。

分组由本项目自选，开发与回归题都已公开可见。脚本没有调用用户模拟模型、自然语言断言裁判或完整评分流程。适配器能验证状态转换与工具边界，无法代表对任意英文或中文话术的理解率。



### 自由对话对照

使用同一 τ² 环境运行 `python -m scripts.fetch_tau2` 后，英文语言包也会按固定摘要校验。启动本机模型，再在 `.venv-tau` 中执行 `python -m eval.free_tau`。官方 UserSimulator 根据任务场景生成未预先编写的英文消息，Orchestrator 驱动对话，EnvironmentEvaluator 比较数据库。客服端 [FreeExchangeAgent](../integrations/free_agent.py)按实际用户原话归纳有限的英文换货条件，沿用脚本对照的工具调用与确认复查。它未接入网页的中文规划器。[范围检查](../integrations/scope.py)在顾客的条件句只提到部分商品时撤销旧待确认项，要求明确范围，然后重新报价，再索取独立授权。工具名、参数、工具错误、回复、用户模型用量和数据库裁判结果见[自由对话实测](../eval/results/free-tau.json)。评分限制和旧版对照见[实验报告](experiments.md)。

## 7. 成本和可观测性

每个变更请求生成 request_id。这个编号关联会话事件、转发给模型服务的请求头和成功时的申请回执。模型与最终确认是不同的 HTTP 请求，按 session_id、generation 和预览版本串联。对每一轮，elapsed_ms 计到业务结果产生，包含等待写锁和解析耗时，不含网络回传及最后的 SQLite 提交。model_ms 包含到模型服务的网络往返、SDK 和工具时间。retry 表示同一成功版本的确认重放，不代表模型供应商内部重试次数。

```powershell
.\.venv\Scripts\python.exe scripts/cost.py --db var/retail.sqlite3
# 本机推理没有按 token 计费的 API，显式按零费率核算
.\.venv\Scripts\python.exe scripts/cost.py --db var/veadk.sqlite3 --input-per-million 0 --output-per-million 0
```

[成本脚本](../scripts/cost.py)以只读连接统计所选数据库内的全部会话代次，累计所有模型请求的输入与输出 token，包含没有办成的尝试。若混用模型、地区或计价方式，建议分库，分别计算后加总。

- 模型 API 费用 =（输入 token × 每百万输入单价 + 输出 token × 每百万输出单价）÷ 1,000,000。
- 单次成功申请的模型费用 = 总模型费用 ÷ 有效写入次数。重复确认不增加分母。没有成功申请、没有提供单价，或任一模型轮次缺少用量时，相应结果为 null，避免误报为零。
- 本机三轮实测合计 4,769 输入 token、85 输出 token，明确按本地零 API 费率计算，模型 API 费用为 0。硬件折旧、电力、模型加载和人员时间未计入。探针和离线评测不在业务账本内。真实云账单还可能区分缓存、推理、阶梯价格与独立服务费用，应以供应商账单为准。
- 业务总成本还需纳入运行时、数据库、网络、日志、人工接手和失败重试。按相同计费周期总和除以成功申请数，另报未确认写入次数、异常转人工比例和端到端延迟分布。不能拿一次请求或本地样本外推客户节省金额。

## 8. 容器与本地持久化

[Dockerfile](../Dockerfile)基于 Python 3.12 slim，使用非 root 用户运行单个 Uvicorn 进程。镜像只包含主服务、运行依赖和最小模拟数据。[Compose](../compose.yaml)绑定 127.0.0.1:8011，容器根文件系统只读，持久化目录为 /app/var，临时目录使用 tmpfs。默认离线。容器内的 127.0.0.1 指向容器本身，需要接本机模型时优先采用上文的本机双进程方式。

```powershell
docker compose config --quiet
docker compose up --build -d
docker compose ps
Invoke-RestMethod http://127.0.0.1:8011/health
docker compose restart retail
docker compose down
```

检查健康后先走一轮申请，记下申请编号，再重启容器并在原标签页刷新。应读到相同回执。down 默认保留命名卷。不要将带数据的卷、.data、.env 或模型权重打包进镜像。本项目开发过程对 Compose 做了静态配置校验，容器实机结果以[独立验收](acceptance.md)记录为准。

## 云端试运行方案

已提供[私网试点操作手册](pilot.md)。默认只启用规则，通过单独的 Compose 文件可以切到固定内部 llama.cpp。两种配置已解析，应用切换与 SQLite 备份恢复已在本机测试。下文是云资源和真实系统接入的后续设计。

本节给出未来试运行方案。没有创建云资源，没有向方舟发送请求，没有取得真实云端价格或吞吐结果。

1. **先确定接入范围。** 将浏览器与业务 API 放在受控入口后，运行时只处理偏好解析。业务层继续负责身份、商品、报价、确认和写入。演示身份、裸会话 ID、故障模拟和重置接口都不能直接对公网开放。接入真实业务前要改用正式身份与订单权限体系，移除演示路由，限定可用工具并对用户输入做数据最小化。
2. **可选模型。** 按[火山方舟兼容接口文档](https://docs.volcengine.com/docs/ark/integrate-third-party-tools?lang=zh)核对所选区域和模型是否支持工具调用。常规北京区域兼容地址可配置为 `https://ark.cn-beijing.volces.com/api/v3`。在 VeADK 进程设置 MODEL_AGENT_API_BASE、MODEL_AGENT_NAME 和由密钥管理注入的 MODEL_AGENT_API_KEY，主服务只配置私网 RETAIL_VEADK_URL。若只试直连 JSON 提取，改用三项 RETAIL_OPENAI_* 配置。模型调用可能计费，必须先取得预算并设置限额。不要把生产密钥写进镜像、日志、仓库或浏览器。
3. **托管与网络。** 先在私有容器网络验证 /interpret 合约。若选用 [AgentKit Runtime 自定义镜像](https://docs.volcengine.com/docs/agentkit/create-runtime?lang=zh)，需另行按照当前运行时协议封装 SDK 服务，配置启动命令、健康检查、调用入口、执行角色、出站模型白名单和私网访问，验证平台鉴权与请求编号传递。当前 Dockerfile 是主服务镜像，不能直接作为 AgentKit Runtime 协议的交付证明。
4. **订单一致性。** SQLite 适合当前单机演示。跨实例时将申请和确认版本存入事务数据库并按真实商城、顾客与订单建立唯一约束，不再用会话代次区分同一真实订单。与外部订单服务约定幂等键及查询接口。超时时先按同一键查结果，库存、价格或余额变化均须重新确认。外部接口与本地数据库不存在自动分布式原子性，应配套待处理事件、对账与人工补偿。
5. **小流量验收。** 先复跑相同离线脚本与故障案例，再用脱敏模拟数据做只读影子流量。分别对比规则模式、模型直连与 VeADK 工具链的提取正确率、失败原因、冷启动、P50/P95、每单费用和转人工。出现未经确认写入、重复写入或复核失败仍提交时立即停用写入路径，保留回执与审计，退回人工。未核对成本和错误分布前不扩大流量。

## 9. 修改后的最短验证路径

|改动|应复跑的检查|
|---|---|
|中文表达、候选与价格|tests/test_exchange.py、tests/test_safety.py、eval/acceptance_http.py|
|模型字段、工具或提示词|tests/test_provider.py、scripts.smoke_veadk、eval.veadk_local、eval.veadk_flow|
|会话状态与持久化|并发确认、改口后旧版本、进程重启、重复请求和跨会话隔离|
|英文适配器和评测数据|eval/check.py、scripts/fetch_tau2.py、eval.run_tau、eval.free_tau，检查失败报告并与原 JSON 对照|
|逐步规划和暂停恢复|tests/test_planning.py、eval.web --local、eval.benchmark、eval.validate_reports|
|业务幂等和试点切换|eval.shared_http、tests/test_pilot.py、eval.pilot_switch、两份 Compose 配置|
|页面与容器|核验、编辑、模拟缺货、重置、刷新回执，另验镜像健康和卷持久化|

所有开发与生产模式共用的代码都应从顾客输入和商品数据推导结果。新增样例时先在测试中定义预期，再拓展匹配器，不向解析器注入题号、标准 SKU 或参考差价。
