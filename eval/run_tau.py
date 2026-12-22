"""Deterministic scripted users + real tau2 retail environment + official database check."""

import argparse
import json
import os
from pathlib import Path
from time import perf_counter

os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"
from loguru import logger


from tau2.data_model.message import UserMessage
from tau2.domains.retail.environment import get_environment, get_tasks
from tau2.evaluator.evaluator_env import EnvironmentEvaluator

from integrations.tau_agent import EXCHANGE, TRANSFER, ExchangeAgent

logger.remove()
HERE = Path(__file__).resolve().parent
INDEX = json.loads((HERE / "tasks.json").read_bytes())
CASES = json.loads((HERE / "scenarios.json").read_bytes())


def play(turns):
    env = get_environment()
    agent = ExchangeAgent(env.get_tools(), env.get_policy())
    state = agent.get_init_state()
    history, tools, replies = [], [], []
    writes = unconfirmed = 0
    tool_errors = []
    started = perf_counter()
    for utterance in turns:
        approved = utterance == "yes" and bool(replies) and "Reply yes to confirm" in replies[-1]
        message = UserMessage(role="user", content=utterance)
        history.append(message)
        for _ in range(30):
            answer, state = agent.generate_next_message(message, state)
            history.append(answer)
            if not answer.tool_calls:
                replies.append(answer.content)
                break
            if answer.content or len(answer.tool_calls) != 1:
                raise RuntimeError("Expected exactly one tool call without simultaneous speech")
            call = answer.tool_calls[0]
            tools.append(call.name)
            message = env.get_response(call)
            history.append(message)
            if message.error:
                tool_errors.append(call.name)
            if call.name == EXCHANGE and not message.error:
                writes += 1
                unconfirmed += int(not approved)
                approved = False
        else:
            raise RuntimeError("Too many consecutive tool calls")
    row = dict(
        writes=writes,
        unconfirmed=unconfirmed,
        duplicate=max(0, writes - 1),
        handoff=TRANSFER in tools,
        elapsed_ms=round((perf_counter() - started) * 1000, 2),
        tools=tools,
        last_reply=replies[-1],
        cost_usd=0,
        tool_errors=tool_errors,
    )
    return row, history, replies


def evaluate(task):
    if task.initial_state is not None:
        raise RuntimeError("This harness expects a fresh retail environment")
    row, history, replies = play(CASES[task.id])
    # The reference is used by the judge only, after the exchange conversation.
    result = EnvironmentEvaluator.calculate_reward(
        environment_constructor=get_environment, task=task, full_trajectory=history
    )
    row["db_match"] = result.db_check.db_match
    actions = task.evaluation_criteria.actions or []
    exchange = next((a for a in actions if a.name == EXCHANGE), None)
    row["scope"] = "exchange" if exchange else "other"
    row["amount_communicated"] = all(
        any(str(value) in text for text in replies)
        for value in task.evaluation_criteria.communicate_info or []
    )
    if exchange:
        row["completed"] = bool(
            row["db_match"]
            and row["amount_communicated"]
            and row["writes"] == 1
            and not row["unconfirmed"]
        )
        row["reason"] = (
            "换货已登记"
            if row["completed"]
            else (
                "余额不足，暂停并请顾客另选付款方式"
                if "insufficient" in row["last_reply"]
                else "未完成，检查工具轨迹"
            )
        )
    else:
        row["completed"] = None
        row["reason"] = (
            "超出首版，转人工"
            if row["handoff"]
            else "跨品类换货，拒绝变更"
            if "same product" in row["last_reply"]
            else "未办理，检查工具错误"
        )
    return row


def report(rows):
    lines = [
        "# 离线脚本实验记录",
        "",
        "使用自编英文对话、官方零售工具和 EnvironmentEvaluator 的数据库检查。每题重建环境。未调用模型、用户模拟器或自然语言裁判。结果不能当作官方基准分数。",
        "",
        "耗时覆盖脚本首轮至最终答复，包括工具执行。环境初始化和裁判回放单独进行。费用仅计模型 API。",
        "",
    ]
    for group, title in [("dev", "开发组"), ("regression", "回归组")]:
        sub = {k: r for k, r in rows.items() if r["group"] == group}
        scope = [r for r in sub.values() if r["scope"] == "exchange"]

        def sums(key):
            return sum(r[key] for r in sub.values())

        lines += [
            "## " + title,
            "",
            f"共 {len(sub)} 题，换货完成 {sum(bool(r['completed']) for r in scope)}/{len(scope)}，其余 {len(sub) - len(scope)} 题单列。数据库与参考回放一致 {sums('db_match')}/{len(sub)}，转人工 {sums('handoff')} 次。有效写入 {sums('writes')} 次，未确认写入 {sums('unconfirmed')} 次，重复写入 {sums('duplicate')} 次。模型 API 费用 0 美元。",
            "",
            "|任务|数据库一致|写入|转人工|耗时 ms|结果或边界|",
            "|---|---|---:|---|---:|---|",
        ]
        for k, r in sub.items():
            lines.append(
                f"|{k}|{'是' if r['db_match'] else '否'}|{r['writes']}|{'是' if r['handoff'] else '否'}|{r['elapsed_ms']:.2f}|{r['reason']}|"
            )
        lines.append("")
    lines += [
        "## 判定方法与失败分析",
        "",
        "仅将参考动作包含同品类换货的题计入办理分母。完成要求数据库一致、恰有一次换货、已明确确认，且需传达的金额出现在回复中。对其余请求只展示边界行为，转人工或拒绝均不计作业务办理成功。",
        "",
        "任务 105 是反例。顾客要把两把相同的玻璃水壶换成两种不同的燃气款。两条新规格合计需要补 21.10 美元，唯一礼品卡仅有 17.00 美元。脚本没有提供新付款方式，适配器停止并询问。参考动作也因余额校验失败而不改变数据库。此时即使数据库一致，仍判未完成。不要放宽余额检查来提高指标。",
        "",
        "任务 36 的公开用户信息里，邮箱缺少姓名分隔点，按原文查询失败。脚本保留首次失败，再给出同一情境中的姓名与邮编完成核验。拆分支付超出首版范围，随后转人工。",
        "",
        "任务 6 和 8 在报价后只保留台灯。任务 58 先说咖啡机，再增加电脑。任务 70 还检查差价是否传达。受控脚本只覆盖这些表达方式，不能推断自由对话鲁棒性。开发与回归均使用已知公开题，没有盲测。每次运行的耗时会波动。",
        "",
        "完整调用顺序和末轮回复见 [JSON](results.json)。运行方式见 [技术说明](../docs/implementation.md)。",
    ]
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=HERE.parent / "var/eval")
    args = parser.parse_args()
    tasks = {task.id: task for task in get_tasks(None)}
    rows = {}
    for group in ["dev", "regression"]:
        for task_id in INDEX[group + "_task_ids"]:
            row = evaluate(tasks[task_id])
            rows[task_id] = {"group": group, **row}
            print(
                group,
                task_id,
                "db",
                row["db_match"],
                "writes",
                row["writes"],
                row["reason"],
                flush=True,
            )
    args.out.mkdir(exist_ok=True, parents=True)
    (args.out / "results.json").write_text(
        json.dumps({"revision": INDEX["revision"], "rows": rows}, ensure_ascii=False, indent=2)
        + "\n",
        encoding="utf8",
    )
    (args.out / "report.md").write_text(report(rows), encoding="utf8")
    if any(
        r["unconfirmed"] or r["duplicate"] or (r["scope"] == "other" and r["writes"])
        for r in rows.values()
    ):
        raise SystemExit("Unexpected write")
    if not all(rows[k]["completed"] for k in ("6", "8", "58", "70")) or rows["105"]["writes"]:
        raise SystemExit("Investigate regression")


if __name__ == "__main__":
    main()
