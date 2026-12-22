# 用本机模型重跑，观察哪些判断交给了模型

本实验使用 [Qwen3-1.7B 的官方 GGUF 权重](https://huggingface.co/Qwen/Qwen3-1.7B-GGUF) 和 [llama.cpp 推理服务器](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md)。服务只监听 127.0.0.1。这个环境里使用的模型别名是 `local-qwen`。日志中的 `openai` 表示兼容接口类型，本实验没有向公网模型发送业务请求。

## 第一步　启动模型

已准备好本机学习目录时，双击相邻 `Agent-Lab` 文件夹内的 `00-Start-Qwen.cmd`。等待命令行出现模型加载完成的提示，保持该窗口打开。另开 PowerShell 运行下列检查。

```powershell
Invoke-RestMethod http://127.0.0.1:18183/health
(Invoke-RestMethod http://127.0.0.1:18183/v1/models).data | Select-Object id
```

健康检查应为 ok，名称应为 local-qwen。若端口已被其他服务占用，先确认正在运行的模型。不要把任何云服务的真实密钥填入本地演示。

**换电脑时如何重建。** 从 [llama.cpp b13604](https://github.com/ggml-org/llama.cpp/releases/tag/b13604) 获取对应平台的运行包。本次 Windows 电脑用的是 Vulkan x64 版本，下载后解压到 `llama` 目录。把模型页中的 `Qwen3-1.7B-Q8_0.gguf` 放在同级目录，模型文件约 1.83 GB，不随仓库分发。在该目录运行如下命令。显存不足时将 `-ngl auto` 改成 `-ngl 0`，推理速度会变慢。

```powershell
Get-FileHash .\Qwen3-1.7B-Q8_0.gguf -Algorithm SHA256
.\llama\llama-server.exe -m Qwen3-1.7B-Q8_0.gguf --host 127.0.0.1 --port 18183 --alias local-qwen --reasoning off --jinja -c 8192 -np 1 -ngl auto --seed 42 --no-ui
```

本次模型的 SHA-256 为 `061b54daade076b5d3362dac252678d17da8c68f07560be70818cace6590cb1a`。关闭思考输出是为了让接口收到干净的结构化回答。温度为 0，单并发。即便参数相同，模型版本、推理引擎、硬件或聊天模板变化也可能改变输出。以自己重跑的记录为准。

## 第二步　用真实服务做一遍

打开项目根目录，执行 `.\start.cmd local`，访问 [8011 工作台](http://127.0.0.1:8011/)。如果已在跑离线版，请先用 Ctrl+C 停止那个窗口，避免端口冲突。`/health` 应显示 `mode=openai`。本地模型入口在 [retail/local.py](../retail/local.py)，这里固定使用回环地址，不发送任何真实密钥。

另开 PowerShell，运行 `.\.venv\Scripts\python.exe eval\local_model.py`。它在 FastAPI 测试客户端中创建独立会话，模型请求实际通过 HTTP 发给运行中的 llama.cpp。另已在浏览器操作本地模型版核对前三轮。需要重现 HTTP 事务、并发和重启时运行 `.\start.cmd test`。

|本轮新要求|后端合并结果|应补美元|本次观测输入 / 输出词元|
|---|---|---:|---:|
|8、9、7 bar，礼品卡|只换咖啡机|42.05|473 / 16|
|加一台价格最低的 i7 或以上|保留咖啡机并加入电脑|42.55|466 / 7|
|电脑先不换了|仅删电脑|42.05|461 / 8|
|把处理器提高到 i9|恢复电脑，礼品卡不足|280.90|465 / 7|
|改信用卡|金额不变，允许进入确认|280.90|463 / 7|

这些是一次本地运行记录，五轮均未登记申请。模型只产生增量字段。数字来自业务报价。模板和版本改变时词元数会变化，金额和能否提交才是业务断言。

## 第三步　分析失败再复测

原始提示把示例、历史状态和当前用户话语混在长文本中。模型曾将“笔记本换最便宜的 i7 或更高”解释为删除笔记本，还曾把本轮 i9 解析为 i7。调整后将示例分成用户与助手消息，直接提取模式只传本轮原话和待澄清字段，服务端负责保留上一轮条件。对照 [消息构造](../retail/provider.py)、[增量合并](../retail/dialogue.py) 与 [实测脚本](../eval/local_model.py)。

**另一组独立实验采用 VeADK。** [工具调用日志](../eval/veadk-local.json) 包含真实模型和 SDK 请求，7 个样例中 6 个字段匹配。对于“我先不换咖啡机，电脑照旧换便宜的 i7”，工具提议冲突，系统拦截。成功一次和普遍可靠是两个问题。正式使用前还要采集同义改写、否定和复杂并列。详见 [一次完整的 VeADK 业务调用](../eval/veadk-flow.json) 与 [分环境复现](implementation.md)。

## 第四步　分清故障在何处

- 健康检查失败，先检查模型是否完成加载以及 18183 端口是否被占用。
- `/test` 返回 502，先对相同输入检查模型是否返回合法 JSON、是否给出互相矛盾的字段。不要直接绕过类型校验。
- 能生成 JSON 但金额不对，先看提议中的 CPU、压力优先级和删除动作，再看候选筛选。金额由服务计算，增加模型输出长度不会修复定价逻辑。
- 需要回到可预测的演示时，停止应用后用 `.\start.cmd` 重启。最后停止模型窗口释放推理资源。

## 第五步　看模型根据工具结果选下一步

本机直连入口自动启用规划器，默认仍按固定流程办理。打开「模型逐步查询」模式，先发第一条咖啡机需求。按下一步查询，查看每一步的可选集合和实际输入。点击「暂停」再刷新，恢复后可继续运行。查到 9 bar 后检查 `plan.steps` 中没有无故再查 7 bar。点击「确认换货」前不会登记申请。规划请求要求模型端点支持 JSON 对象和可核算的用量，返回格式异常会触发有限重试和暂停。

若选择 VeADK 提取，独立主服务还需指定 `RETAIL_PLANNER_URL=http://127.0.0.1:18183/v1` 与 `RETAIL_PLANNER_MODEL=local-qwen`。按[安装与启动](implementation.md)配置两套环境。VeADK 每轮只调用一次 `propose_preferences`，不再追加模型总结。逐步规划的多次兼容模型调用有独立的请求号和用量。不要把这两段合计误写成一次推理。

```powershell
.\.venv\Scripts\python -m eval.benchmark --profiles openai openai-agent --repeats 2
.\.venv\Scripts\python -m eval.benchmark --profiles veadk veadk-agent --repeats 2
.\.venv\Scripts\python -m eval.web --local
.\.venv-tau\Scripts\python -m eval.free_tau
```

测量时让其他请求暂停，避免单槽模型排队影响耗时。自由对话单独使用 0.25 温度，模拟顾客由官方 UserSimulator 生成。结果的用途与限制见[实测报告](experiments.md)。仅在需要验证内部试点开关时运行 `python -m eval.pilot_switch`，它会在测试进程中将内部模型服务名映射至本机真实端点。
