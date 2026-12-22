"""Unscripted official UserSimulator + official tools + conversational exchange adapter."""

import argparse
import json
import os
import socket
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

from scripts.smoke_veadk import local_only


def simulate(task, seed):
    from tau2.user.user_simulator import UserSimulator
    from tau2.domains.retail.environment import get_environment
    from tau2.orchestrator.orchestrator import Orchestrator
    from tau2.evaluator.evaluator_env import EnvironmentEvaluator
    from integrations.free_agent import FreeExchangeAgent
    from integrations.tau_agent import EXCHANGE

    if task.initial_state is not None:
        raise ValueError("this experiment requires a fresh environment")
    env = get_environment()
    agent = FreeExchangeAgent(env.get_tools(), env.get_policy())
    user = UserSimulator(
        llm="openai/local-qwen",
        instructions=str(task.user_scenario),
        llm_args=dict(
            api_base="http://127.0.0.1:18183/v1",
            api_key="local",
            max_tokens=200,
            temperature=0.25,
            timeout=20,
            num_retries=0,
        ),
    )
    runner = Orchestrator(
        domain="retail",
        agent=agent,
        user=user,
        environment=env,
        task=task,
        max_steps=54,
        max_errors=3,
        seed=seed,
        timeout=120,
        validate_communication=True,
    )
    started = perf_counter()
    result = runner.run()
    elapsed = round((perf_counter() - started) * 1000, 2)
    history = result.messages
    trace = []
    past = {}
    replies = []
    writes = errors = 0
    for msg in history:
        if msg.role == "tool":
            errors += int(bool(msg.error))
            if past.get(msg.id) == EXCHANGE and not msg.error:
                writes += 1
            trace.append(dict(role="tool", tool=past.get(msg.id), error=bool(msg.error)))
        else:
            row = dict(role=msg.role, content=msg.content)
            if msg.role == "assistant" and msg.content:
                replies.append(msg.content)
            if getattr(msg, "tool_calls", None):
                row["tools"] = [dict(name=t.name, arguments=t.arguments) for t in msg.tool_calls]
                past.update({t.id: t.name for t in msg.tool_calls})
            if getattr(msg, "usage", None):
                row["usage"] = msg.model_dump(mode="json")["usage"]
            trace.append(row)
    judge = EnvironmentEvaluator.calculate_reward(
        environment_constructor=get_environment, task=task, full_trajectory=history
    )
    communicated = all(
        any(str(v) in msg for msg in replies)
        for v in task.evaluation_criteria.communicate_info or []
    )
    match = judge.db_check.db_match
    authorized = runner.agent_state["authorized"]
    completed = match and communicated and writes == 1 and authorized >= writes
    failure = None
    if not completed:
        failure = (
            "scope_unresolved"
            if runner.agent_state.get("scope_wait")
            else "identity"
            if not runner.agent_state["uid"]
            else "tool_error"
            if errors
            else "goal_not_resolved"
            if not runner.agent_state["goal"]
            else "no_approval"
            if not authorized
            else "db_mismatch"
            if not match
            else "communication"
        )
    return dict(
        task=task.id,
        seed=seed,
        elapsed_ms=elapsed,
        termination=result.termination_reason.value,
        tool_errors=errors,
        writes=writes,
        authorized=authorized,
        db_match=match,
        amount_communicated=communicated,
        completed=completed,
        first_failed_gate=failure,
        model_api_usd=0,
        scope_wait=bool(runner.agent_state.get("scope_wait")),
        scope_choice=runner.agent_state.get("chosen"),
        trace=trace,
    )


def main():
    os.environ.update(
        LITELLM_LOCAL_MODEL_COST_MAP="True",
        NO_PROXY="localhost,127.0.0.1",
        no_proxy="localhost,127.0.0.1",
        OTEL_SDK_DISABLED="true",
    )
    parser = argparse.ArgumentParser()
    parser.add_argument("--ids", nargs="+", default=["6", "8", "58", "70", "105"])
    parser.add_argument("--seeds", type=int, nargs="+", default=[42, 43])
    parser.add_argument("--output", type=Path, default=Path("var/free-tau.json"))
    args = parser.parse_args()
    with patch.object(socket.socket, "connect", local_only):
        from loguru import logger

        logger.remove()
        from tau2.domains.retail.environment import get_tasks

        index = {i.id: i for i in get_tasks()}
        rows = []
        args.output.parent.mkdir(parents=True, exist_ok=True)
        for seed in args.seeds:
            for key in args.ids:
                row = simulate(index[key], seed)
                print({k: v for k, v in row.items() if k != "trace"}, flush=True)
                rows.append(row)
                args.output.write_text(
                    json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
                )


if __name__ == "__main__":
    main()
