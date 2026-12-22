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
    from google.adk.tools import ToolContext
    from veadk import Agent, Runner

    proposals = []
    usage = {"model_calls": 0, "tool_calls": 0, "prompt_tokens": None, "completion_tokens": None}

    # The consumer already has a structured edit. Stop after the tool to avoid a second generation.
    def propose_preferences(
        tool_context: ToolContext,
        min_cpu: int | None = None,
        pressures: list[int] | None = None,
        payment: Literal["gift_card", "credit_card"] | None = None,
        remove_laptop: bool = False,
        remove_coffee: bool = False,
        action: Literal["edit", "clear", "repeat", "clarify", "handoff", "explain"] = "edit",
    ) -> dict:
        """记录顾客本轮提出的换货偏好。只提供发生变化的参数，不提交订单。

        Args:
            min_cpu: 换笔记本时需要的最低 CPU 等级。i7 或更高填整数 7。
            pressures: 咖啡机压力，按偏好顺序给出整数列表，忽略容量。
            payment: 礼品卡填 gift_card，信用卡填 credit_card。
            remove_laptop: 顾客明确说电脑不换了才为 true。
            remove_coffee: 顾客明确说咖啡机不换了才为 true。
            action: 默认 edit，全部撤回 clear，重新报价 repeat，无法理解 clarify，转人工 handoff，确认 explain。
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
            )
        )
        tool_context.actions.skip_summarization = True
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
        model_extra_config={
            "tool_choice": "required",
            "temperature": 0,
            "num_retries": 0,
            "timeout": 45,
        },
        instruction="""你是售后换货助手，每轮必须调用一次工具 propose_preferences，不可直接回复或输出 JSON。调用成功后只回复 OK。
提取本轮变化。忽略“照旧”“原先计划”等描述。请省略所有未变化的字段，遗漏项由系统继承。
对每件商品分别决定去留。继续用旧的、不动、保留原物指移除该商品，设置 remove 标记，不再填写该件的规格。只换一种商品时移除另一种。付款以新选的卡种为准，原付款不变时省略。
“暂时不要换电脑，只想换咖啡机到 6 bar”调用参数 remove_laptop=true, pressures=[6]。
“不换咖啡机，电脑升级到 i5，刷礼品卡”调用参数 remove_coffee=true, min_cpu=5, payment=gift_card。\n“不要用信用卡，换成礼品卡”调用参数 payment=gift_card。
“咖啡机先试 7 bar，没货就试 6 bar，笔记本至少 i9，礼品卡补差价”调用参数 pressures=[7,6], min_cpu=9, payment=gift_card。
编辑要求省略 action。单独要求全部撤销时用 action=clear。""",
        tools=[propose_preferences],
        after_model_callback=count_tokens,
    )
    runner = Runner(agent=agent, app_name="retail_preferences")
    await runner.run(
        messages=(f"本轮待补充的品类是 {body.focus}。\n" if body.focus else "") + body.text,
        session_id=rid,
        run_config=RunConfig(max_llm_calls=1),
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
