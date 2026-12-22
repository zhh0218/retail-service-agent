# 单机私网试点与回退

[实现说明](implementation.md) · [实测报告](experiments.md) · [部署配置](../compose.pilot.yaml) · [可选本地模型](../compose.pilot-model.yaml)

这套配置面向一台已有的 Linux 测试机。默认没有推理服务，只接受共享模拟订单。准备本地权重后可以切到同一内部网络的 llama.cpp。无需模型 API 密钥。主机、磁盘、带宽、镜像仓库和运维仍可能产生费用。本次只在本机验证配置与应用切换，未申请或部署云资源。

## 1. 先限定访问范围

- 使用独立测试机或独立试点环境，入口只允许指定运维身份通过堡垒机或 SSH 隧道访问。安全组不开放 18111、8011、8080 到公网。应用在宿主机只发布 `127.0.0.1:18111`，模型无发布端口。
- 新建独立数据卷，不挂载个人开发数据库。`RETAIL_PILOT=1` 强制共享订单，关闭 OpenAPI、调试探针、库存注入和重置。租户由服务器配置，浏览器不能指定。一个租户只有一张公开模拟订单，确认后同租户全部会话共享回执。
- 邮编和姓名只是业务演练。知道公开样例的人都能核验并看到共享对话，所以只给授权的单个试验小组使用，禁止放入真实资料。正式使用前需要登录态绑定、组织权限、数据留存和删除机制、网关限流与真实订单接口。
- Compose 设置内部网络、非 root 用户、只读根目录、资源上限和滚动日志。SQLite 需要同一宿主机本地持久卷。禁止把该文件跨主机共享写入。
- 准备固定版本镜像与校验过的权重。示例中的模型镜像默认使用上游 `server` 标签供验证，长期运行应把 `PILOT_LLAMA_IMAGE` 改为本地已核验的不可变镜像摘要。不要让测试人员自行替换镜像或挂载路径。基础镜像拉取、构建与运行时网络隔离分开安排。

## 2. 从离线模式开始

在仓库根目录执行以下 Bash 命令。构建需要可用的软件源，或预先导入镜像。为每次发布指定独立镜像标签并留存上个标签。首次操作前先检查主机磁盘、端口和卷名。

```bash
export RETAIL_IMAGE="retail-pilot:$(git rev-parse --short HEAD)"
export PILOT_TENANT=training-team
export PILOT_DB_FILE=pilot.sqlite3
docker compose -f compose.pilot.yaml config --quiet
docker compose -f compose.pilot.yaml build retail
docker compose -f compose.pilot.yaml up -d --no-build
curl -fsS --retry 15 --retry-all-errors http://127.0.0.1:18111/health
```

检查返回的 `pilot=true`、`mode=offline`、`planner=false`。在自己的终端通过已获授权的 SSH 连接建立转发，例如 `ssh -N -L 18111:127.0.0.1:18111 user@private-host`，然后访问本机 18111。先完成核验、报价、改口和旧版本拒绝测试。需要保留可反复测试的订单时，停在确认前。

## 3. 可选的隔离模型

在测试机核验并放置 Qwen3-1.7B-Q8_0.gguf，保证 UID 10001 可读。校验值和来源见[本地模型](local-model.md)。额外的 Compose 文件会开启唯一支持的模型开关 `RETAIL_PILOT_MODEL=llama`。只运行一个 CPU 推理进程，最多 4 核、5 GiB，主服务最多 1 核、512 MiB。主机还需为操作系统与文件缓存留足资源。实际容量应根据冷启动、超时和高峰负载测量。

```bash
export PILOT_GGUF=/srv/models/Qwen3-1.7B-Q8_0.gguf
sha256sum "$PILOT_GGUF"
docker compose -f compose.pilot.yaml -f compose.pilot-model.yaml config --quiet
docker compose -f compose.pilot.yaml -f compose.pilot-model.yaml up -d --no-build
docker compose -f compose.pilot.yaml -f compose.pilot-model.yaml exec -T retail \
  python -c "from urllib.request import urlopen; print(urlopen('http://llama:8080/health',timeout=5).read())"
curl -fsS http://127.0.0.1:18111/health
```

`service_started` 只保证容器已启动，模型加载须另查内部健康接口。主服务的 `planner=true` 也只表示已配置。模型未就绪时保持暂停，等健康后再用隔离订单验证一轮实际查询。

[受限模型配置](../retail/pilot.py)把提取和规划固定到 `http://llama:8080/v1/chat/completions` 的 `local-qwen`。关闭代理和重定向，禁发授权头。忽略普通配置中的地址、模型密钥和 VeADK 地址。未知试点选项拒绝启动。`RETAIL_PILOT_MODEL` 在普通开发模式下无效。

[本地受控测试](../eval/pilot_switch.py)把测试进程内的固定服务名映射到 127.0.0.1:18183，拒绝其他连接。用真实 llama.cpp 连续跑离线、启用、回退并核对同一份 SQLite 快照。命令为 `python -m eval.pilot_switch`。[实测结果](../eval/results/pilot-switch.json)记录 6 个模型请求和 0 次申请写入。此处没有启动容器，不能替代目标机上的挂载权限、网络和性能检查。

## 4. 备份、回退与核账

每次变更前暂停接入、等待正在提交的请求结束。先记录当前镜像、租户、数据库文件名、最后一条申请和回执数量。用 [SQLite 备份工具](../retail/snapshot.py)在线复制，自动执行完整性与外键校验。备份文件名必须未被使用。把校验过的副本另存到受限的独立介质，以防整卷丢失。

```bash
docker compose -f compose.pilot.yaml exec -T retail \
  python -m retail.snapshot /app/var/pre-upgrade.sqlite3
```

模型异常时先停用可选服务并切回离线，使用原库和原业务键。关闭试点入口后执行，避免在途请求受到影响。

```bash
docker compose -f compose.pilot.yaml -f compose.pilot-model.yaml stop llama
docker compose -f compose.pilot.yaml up -d --no-build --force-recreate retail
curl -fsS --retry 15 --retry-all-errors http://127.0.0.1:18111/health
```

代码回退优先复用最新数据并选用与当前表结构兼容的已验收镜像。若必须回到升级前的数据库，先停止写入并保存最新库，再把旧备份恢复到**新文件**。不要覆盖当前库或移除数据卷。若两次备份之间有有效申请，先核对差异并补齐回执，保持入口关闭直到一致。旧版若缺少共享订单约束，不可恢复线上写入。

```bash
docker compose -f compose.pilot.yaml stop retail
docker compose -f compose.pilot.yaml run --rm --no-deps retail \
  python -m retail.snapshot /app/var/latest.sqlite3
docker compose -f compose.pilot.yaml run --rm --no-deps retail \
  python -m retail.snapshot /app/var/restored.sqlite3 --source /app/var/pre-upgrade.sqlite3
export PILOT_DB_FILE=restored.sqlite3
export RETAIL_IMAGE=retail-pilot:previous-verified-tag
docker compose -f compose.pilot.yaml up -d --no-build retail
```

重新核验已有业务订单能读取同一申请号、重放不增加申请、旧版本被拒绝。若出现错误可确认清单、未确认写入或重复申请，停止接入、保全快照与请求号并交人工核查。CPU、内存和日志上限不能替代预算告警。试点还应给主机运行时长、磁盘占用和备份保留期设置上限，按期停机。
