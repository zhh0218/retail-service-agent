# 在本地改源码，再同步到 GitHub

[本仓库](https://github.com/zhh0218/retail-service-agent) · [在线沙盘](https://zhh0218.github.io/retail-service-agent/) · [自动测试与发布记录](https://github.com/zhh0218/retail-service-agent/actions) · [回到教程](learn.md)

## 1. 先确认你在哪一份代码里

本机交付目录名是 `retail-service-agent`。请用 VS Code 或 IntelliJ 的“打开文件夹”选中这个仓库，单独打开终端。上一级目录里可能有其他项目。执行下列命令，检查路径、远端和当前分支。项目自己的主分支是 `main`。

```powershell
git rev-parse --show-toplevel
git remote -v
git status -sb
git log -1 --oneline
```

`origin` 应为 `https://github.com/zhh0218/retail-service-agent.git`。若在另一台电脑从零开始，请先选择一个新位置，运行 `git clone https://github.com/zhh0218/retail-service-agent.git`，再进入克隆出的文件夹。已经有本地仓库时直接在原地修改，避免把一个仓库套进另一个仓库。

## 2. 认清三个相互独立的入口

|想改变什么|从哪里动手|如何看效果|
|---|---|---|
|本地业务与接口|`retail/pricing.py`、`service.py`、`api.py`|重新启动服务，访问 8011|
|本地工作台|`retail/static/`|刷新浏览器，脚本变更时强制刷新|
|本地模型|`retail/provider.py` 和 `retail/local.py`|模型已运行时执行 `.\start.cmd local`|
|公开静态练习|`showcase/index.html`、`app.js`、`style.css`|双击 HTML 或本地预览后推送|
|演示录屏|`showcase/demo.mp4`|录制本地应用后替换，检查首页按钮|
|教程和面试资料|`docs/` 和 `README.md`|用编辑器预览或推送后在仓库查阅|

GitHub Pages 发布的是 `showcase/` 目录。其业务数据由 `eval/export_showcase.py` 生成，来自公开样例。若你修改了业务口径，必须同步检查在线练习的计算和说明。只更新后端不会自动把 Python 或 Java 进程部署到互联网上。想把真实服务放到公网，需要另做运行资源、身份验证、数据隔离、审计与费用控制。

## 3. 动手完成第一次改动

先在干净的主分支同步。如果 `git status` 提示有未提交修改，先查看并保存自己的改动，避免覆盖。创建自己的功能分支。

```powershell
git switch main
git pull --ff-only
git switch -c codex/first-practice
```

第一次可以只改在线练习里的一句提示。例如把首页中的“一笔订单，一次换货”换成自己的说法。用浏览器打开 `showcase/index.html`，检查桌面和窄屏，依次测试改口、旧报价、缺货、确认、重复提交。然后跑本地服务测试。

```powershell
.\start.cmd test
git diff --check
git status --short
git diff -- showcase/index.html
```

有红色异常就先停下。第一次操作只暂存实际修改过的文件。旧分支已有同名时改用新名字。这里以改首页为例。

```powershell
git add -- showcase/index.html
git diff --cached --stat
git diff --cached
git commit -m "Clarify the interactive demo introduction"
git switch main
git pull --ff-only
git merge --ff-only codex/first-practice
git push origin main
```

如果团队设置了主分支保护，可以将功能分支推上去再提 PR。若快进合并失败，先看 `git log --all --graph --oneline -12`，保留两边的修改再解决冲突。不要直接强推。遇到误提交，在确认范围后用 `git revert <提交编号>` 新建一笔反向提交，再复测并推送。

## 4. 看懂发布结果

1. 打开 [Actions](https://github.com/zhh0218/retail-service-agent/actions)。`test` 在干净的 Linux 环境运行测试与真实 HTTP 验收。`container` 单独构建 Compose 服务并访问健康接口。`publish` 在主分支自动测试通过后更新 Pages。
2. `git rev-parse HEAD` 与 `git ls-remote origin refs/heads/main` 的提交号应该一致。它说明源码已同步。Pages 还要等部署任务完成，再打开在线地址强制刷新。
3. 程序运行数据、原始缓存、模型权重、虚拟环境和个人凭据不属于提交内容。遇到登录提示，通过 Git 自带的凭据管理器登录自己的 GitHub，不要把密钥写进远端 URL、README 或截图。
4. 如果修改了公共样例数据，先重跑 `eval/check.py` 与导出工具，再看差异。外部来源和许可也要随之更新。仓库中保存的测试结果和视频代表录制时的版本，实际改过流程后需要重新验证。

## 5. 变更模型、评测和回放时如何同步

1. 在 `eval/transactions.json` 写下新表达、初始清单和期望结果。先冻结预期，再改 `retail/grounding.py` 或工具实现。增加新商品时同步调整定价、证据和表单。不要把参考金额、顾客编号或题号放进模型提示或业务规则。
2. 依次运行 `python -m pytest`、`python -m eval.shared_http` 和 `python -m eval.validate_reports`。脚本会检查现有存档的分组统计、逐行评分、写入和页面回放是否一致。存档不等于新推理。模型配置变化后再按[实测步骤](experiments.md)运行真实模型。
3. 日常重跑保留在 `var`。要发布新记录，先归档旧的失败版本，核对脱敏和统计口径，再明确指定 `python -m eval.benchmark --output eval/results/transactions`。运行 `python -m eval.validate_reports --export` 从实测样例生成 `showcase/traces.js`。回放 UI 逻辑在 `showcase/replay.js`，另一个独立沙盘仍在 `showcase/app.js`。若改变了评测集，应同时检查回放样本是否仍覆盖缺货和冲突。
4. [Pages 工作流](../.github/workflows/pages.yml)同时等待测试与容器任务。CI 在 CPU 上运行规则、跨进程和无头浏览器，验证存档并解析两种试点配置，不下载 Qwen 权重，不在 GitHub 上复现收费模型。实际部署由仓库所有者控制。
