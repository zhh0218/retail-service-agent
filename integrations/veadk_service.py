"""Opt-in VeADK sidecar. One isolated runner and one read-only proposal tool per request."""

import os
from typing import Literal
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Header
from pydantic import Field

from retail.dialogue import Payload, Preferences
from retail.provider import parse_edit

app = FastAPI(title="换货条件解析 · VeADK")


class Prompt(Payload):
    text: str = Field(min_length=1, max_length=500)
    preferences: Preferences = Field(default_factory=Preferences)
    focus: Literal["coffee", "laptop", "both"] | None = None


async def propose(body, rid):
    # Require explicit configuration so the SDK never resolves an account key for this app.
    if not all(
        os.getenv(k) for k in ("MODEL_AGENT_API_KEY", "MODEL_AGENT_API_BASE", "MODEL_AGENT_NAME")
    ):
        raise HTTPException(503, "请配置模型名、接口和模型密钥")
    from google.adk.agents.run_config import RunConfig
    from veadk import Agent, Runner

    proposals = []
    usage = {"model_calls": 0, "tool_calls": 0, "prompt_tokens": None, "completion_tokens": None}

    def propose_preferences(
        min_cpu: int | None = None,
        pressures: list[int] | None = None,
        payment: str | None = None,
        remove_laptop: bool = False,
        remove_coffee: bool = False,
        action: str = "edit",
        focus: str | None = None,
    ) -> dict:
        """记录顾客本轮提出的换货偏好。只提供发生变化的参数，不提交订单。

        Args:
            min_cpu: 换笔记本时需要的最低 CPU 等级。i7 或更高填整数 7。
            pressures: 咖啡机压力，按偏好顺序给出整数列表，忽略容量。
            payment: 礼品卡填 gift_card，信用卡填 credit_card。
            remove_laptop: 顾客明确说电脑不换了才为 true。
            remove_coffee: 顾客明确说咖啡机不换了才为 true。
            action: 默认 edit，全部撤回 clear，重新报价 repeat，无法理解 clarify，转人工 handoff，确认 explain。
            focus: 需要追问规格时填 coffee、laptop 或 both。
        """
        usage["tool_calls"] += 1
        edit = parse_edit(
            dict(
                min_cpu=min_cpu,
                pressures=pressures,
                payment=payment,
                remove_coffee=remove_coffee,
                remove_laptop=remove_laptop,
                action=action,
                focus=focus,
            )
        )
        proposals.append(edit)
        return {"recorded": True}

    def count_tokens(callback_context, llm_response):
        if getattr(llm_response, "partial", False):
            return None
        usage["model_calls"] += 1
        meta = llm_response.usage_metadata
        for key, attr in (
            ("prompt_tokens", "prompt_token_count"),
            ("completion_tokens", "candidates_token_count"),
        ):
            value = getattr(meta, attr, None)
            if value is not None:
                usage[key] = (usage[key] or 0) + value
        return None

    agent = Agent(
        name="retail_preferences",
        model_name=os.environ["MODEL_AGENT_NAME"],
        model_provider="openai",
        model_api_base=os.environ["MODEL_AGENT_API_BASE"].rstrip("/"),
        model_api_key=os.environ["MODEL_AGENT_API_KEY"],
        model_extra_config={"temperature": 0, "num_retries": 0, "timeout": 45},
        instruction="""你是换货助手。每条用户消息都必须调用工具 propose_preferences 一次，提取本轮顾客要求。不能直接输出 JSON，也不要回复文字。工具成功后只回复 OK，不再调用工具。
“笔记本升级到最便宜的 i9”调用参数 min_cpu=9。
“电脑先不换了”调用参数 remove_laptop=true。
“咖啡机先试 7 bar，没有的话试 9 bar，礼品卡补差价”调用参数 pressures=[7,9], payment=gift_card。
多件商品可一次调用。移除其中一件的同时选择另一件时，同时提供对应的 remove 参数与新条件。
只有顾客单独要求确认时才用 explain。编辑换货条件时 action 始终使用 edit，已知规格就不要填 focus。
只提供顾客这次明确提到的参数。""",
        tools=[propose_preferences],
        after_model_callback=count_tokens,
    )
    runner = Runner(agent=agent, app_name="retail_preferences")
    await runner.run(
        messages=(
            "上一轮偏好（不必重复）" + body.preferences.model_dump_json(exclude_none=True) + "\n"
            if body.preferences.model_dump(exclude_none=True)
            else ""
        )
        + (f"需要补充 {body.focus}\n" if body.focus else "")
        + "本轮顾客原话："
        + body.text,
        session_id=rid,
        run_config=RunConfig(max_llm_calls=2),
        save_tracing_data=False,
    )
    if len(proposals) != 1 or usage["tool_calls"] != 1:
        raise ValueError("Expected a single validated tool call")
    return dict(edit=proposals[0].model_dump(), usage=usage)


@app.post("/interpret")
async def interpret(body: Prompt, x_request_id: str | None = Header(None)):
    rid = (
        x_request_id
        if x_request_id and x_request_id.isalnum() and len(x_request_id) <= 64
        else uuid4().hex
    )
    try:
        return await propose(body, rid)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(502, "模型或工具未返回唯一有效的偏好变更") from None
