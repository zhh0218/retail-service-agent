# 本地调用手册

在仓库根目录运行，推荐 Python 3.12。服务自带离线数据，无需登录或模型密钥。

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python -m uvicorn retail.api:app --host 127.0.0.1 --port 8011 --no-access-log
```

已有 uv 时可以直接执行 `uv run --no-project --with-requirements requirements.txt python -m uvicorn retail.api:app --port 8011 --no-access-log`。另开一个终端，运行下面的 Python 示例（需要 `pip install httpx`）。

```python
import httpx
api = httpx.Client(base_url="http://127.0.0.1:8011")
state = api.post("/api/sessions").raise_for_status().json()
url = "/api/sessions/" + state["session_id"]
def post(path, **fields):
    return api.post(url + "/" + path, json=fields).raise_for_status().json()

post("verify", first_name="Ivan", last_name="Hernandez", zip="92133")
post("message", text="咖啡机保留容量和类型，先找 8 bar，没有就看 9、7。用礼品卡。")
both = post("message", text="笔记本换最便宜的 i7 或更高配置")
print(both["preview"], both["writes"])
single = post("message", text="电脑先不换了")
print(single["preview"]["total_cents"], single["writes"])
old = {"version": both["preview"]["version"], "confirmed": True}
assert api.post(url + "/confirm", json=old).status_code == 409
post("reset")
both = post("message", text="咖啡机换 8、9、7 bar，笔记本换最便宜的 i7 或更高，用礼品卡")
version = both["preview"]["version"]
done = post("confirm", version=version, confirmed=True)
retry = post("confirm", version=version, confirmed=True)
assert retry["receipt"] == done["receipt"] and retry["writes"] == 1
print(api.get(url).json()["order"]["status"])
```

## HTTP 契约

`GET /health` 检查服务，`/docs` 可查看 OpenAPI。创建会话后，以下路径均相对于 `/api/sessions/{session_id}`。每次新建都是独立的模拟商城副本。会话 ID 按持有者凭据处理，只在本机使用，禁止把有效 URL 发到公共日志。

|方法和路径|请求体|效果|
|---|---|---|
|GET 当前会话|无|读取持久化快照|
|POST /verify|姓名和邮编见上例，或只传 `{"email":"ivan.hernandez1120@example.com"}`|核验后返回模拟订单|
|POST /message|`{"text":"电脑先不换了"}`|累积条件、重新报价或请求澄清。聊天文字不能提交|
|POST /preview|`{"order_id":"#W5838674","pressures":[8,9,7],"min_cpu":7,"payment":"gift_card"}`|以结构化输入整体替换偏好，省略商品表示本轮不换该件。payment 可选 gift_card 或 credit_card|
|POST /confirm|`{"version":2,"confirmed":true}`|只能使用当前可提交的版本。重复请求读取原回执|
|POST /simulate|`{"action":"stockout"}`、`{"action":"low_balance"}` 或 `{"action":"restore"}`|在报价后模拟首行缺货、礼品卡余额减少或恢复。随后确认触发复核|
|POST /reset|无|清空当前演示进度，保留核验，版本号继续递增，其他会话不受影响|

成功响应顶层有 `session_id, verified, order, preferences, preview, writes, receipt, messages, events`。订单的 `order_id, status` 来自模拟数据。预览包含 `version, lines, total_cents, payment_label, can_confirm, issues`，金额均为美元分。每行包含新旧商品编号、规格、价格、差价和选择原因。未核验时订单为空，未报价时预览为空。写入次数只统计有效的换货申请。冲突用 HTTP 409 表示，返回 `code, message, state`，用最新 state 刷新界面。身份或订单归属错误返回 403，未知会话返回 404，格式错误返回 422。

回放请使用独立会话，记录相对顺序，替换会话 ID。每一轮用最新返回的版本号，不能假定重置后版本从 1 开始。

## 本机 llama.cpp 或其他 Chat Completions 服务

服务启动前在同一个 PowerShell 终端设置。模型名使用本机服务发布的 ID。自带规则模式无需这些变量。

```powershell
$env:RETAIL_OPENAI_BASE_URL = "http://127.0.0.1:8080/v1"
$env:RETAIL_OPENAI_MODEL = "local-model"
$env:RETAIL_MODEL_TIMEOUT = "120"
.\.venv\Scripts\python -m uvicorn retail.api:app --port 8011 --no-access-log
```

`RETAIL_OPENAI_BASE_URL` 也可以是完整的 `/v1/chat/completions` 地址。仅在服务需要时设置 `RETAIL_OPENAI_API_KEY`。默认请求 JSON 对象，若服务不支持 response_format，可设 `RETAIL_JSON_MODE=0` 再重启。不要同时设置 RETAIL_VEADK_URL。建议在专用终端运行，结束后关闭终端即可恢复默认环境。

```powershell
Invoke-RestMethod http://127.0.0.1:8011/health
$body = @{text='咖啡机想换成 8 bar，没有就选 9、7，先用礼品卡'} | ConvertTo-Json
Invoke-RestMethod http://127.0.0.1:8011/test -Method Post -ContentType 'application/json; charset=utf-8' -Body ([Text.Encoding]::UTF8.GetBytes($body)) | ConvertTo-Json -Depth 8
```

`POST /test` 接收 `{"text":"电脑先不换了","preferences":{"min_cpu":7,"pressures":[8,9,7]}}`，可省略 preferences。返回 mode、edit、usage、elapsed_ms、request_id。离线 mode 为 offline，直连本机为 openai，VeADK 为 veadk。预期 edit.remove_laptop 为 true。探针不会创建会话或写入订单，只在显式配置时调用模型。调用失败返回 502，聊天调用失败会撤销旧预览并提示改用表单，不以规则结果冒充模型结果。依赖接口见 [llama.cpp 服务器文档](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md)。
