"""Opt-in HTTP interpreters. Neither endpoint ever sees an order or an approval."""

import json
import os
from http.client import HTTPException
from urllib.request import Request, urlopen

from pydantic import Field

from .dialogue import Edit, Payload

INSTRUCTION = """你是换货条件提取器。只输出一个 JSON 对象，使用下述英文键。没有的键直接省略，不要生成解释、金额、SKU、订单号或提交动作。
只提取本句话的变化，前轮偏好由系统合并。压力按顺序写整数数组 pressures，忽略容量。min_cpu 只允许整数 3、5、7、9（i7及以上填7）。payment 只允许 gift_card 或 credit_card。删去商品用 remove_laptop 或 remove_coffee 布尔值，不能同时提供该件的新条件。缺少规格用 focus=coffee 或 laptop 或 both。
action 默认 edit，全部撤回用 clear，重新报价用 repeat，确认提交用 explain，转人工或非换货用 handoff，不确定用 clarify。
提到希望换成 i 系列处理器代表新增或修改电脑配置，输出 min_cpu。仅当明确说不再换某件商品时才能将对应 remove 字段设为 true。"""

# Examples describe slot changes, never transaction results, SKUs or prices.
EXAMPLES = (
    ("笔记本升级为i9", '{"min_cpu":9}'),
    ("暂时不换咖啡机了", '{"remove_coffee":true}'),
    ("两件全取消", '{"action":"clear"}'),
    ("改刷信用卡吧", '{"payment":"credit_card"}'),
    (
        "咖啡机压力先试7，再试9，电脑至少i7，用礼品卡补",
        '{"pressures":[7,9],"min_cpu":7,"payment":"gift_card"}',
    ),
    ("去掉那台电脑吧", '{"remove_laptop":true}'),
    ("咖啡机要10 bar，没有的话试8或9 bar", '{"pressures":[10,8,9]}'),
    ("都确认，提交订单", '{"action":"explain"}'),
    ("请给我挑一台便宜的i5笔记本", '{"min_cpu":5}'),
)


def edit_messages(text, focus):
    messages = [{"role": "system", "content": INSTRUCTION}]
    for question, reply in EXAMPLES:
        messages.append({"role": "user", "content": question})
        messages.append({"role": "assistant", "content": reply})
    hint = f"待补充字段：{focus}。\n" if focus else ""
    # Merge state in the business layer so old numerals cannot change a new CPU or pressure.
    messages.append({"role": "user", "content": hint + text})
    return messages


class Usage(Payload):
    model_calls: int = Field(default=1, ge=0)
    prompt_tokens: int | None = Field(None, ge=0)
    completion_tokens: int | None = Field(None, ge=0)
    tool_calls: int = Field(default=0, ge=0)


def parse_edit(obj):
    if not isinstance(obj, dict) or not obj:
        raise ValueError("no edit")
    result = Edit.model_validate(obj)
    if result.action == "edit" and not any(result.model_dump(exclude={"action"}).values()):
        raise ValueError("empty edit")
    return result


class Interpreter:
    def __init__(self, mode, url, model=None, key=None, timeout=60, *, requester=urlopen):
        self.requester = requester
        self.mode, self.url, self.model, self.key, self.timeout = mode, url, model, key, timeout
        if mode == "openai" and not model:
            raise ValueError("请配置 RETAIL_OPENAI_MODEL")

    @classmethod
    def configured(cls):
        base = os.getenv("RETAIL_OPENAI_BASE_URL", "").rstrip("/")
        sidecar = os.getenv("RETAIL_VEADK_URL", "").rstrip("/")
        timeout = float(os.getenv("RETAIL_MODEL_TIMEOUT", "60"))
        if sidecar and base:
            raise ValueError("一次只能启用一种模型解析器")
        if sidecar:
            return cls("veadk", sidecar + "/interpret", timeout=timeout)
        if base:
            endpoint = base if base.endswith("/chat/completions") else base + "/chat/completions"
            return cls(
                "openai",
                endpoint,
                os.getenv("RETAIL_OPENAI_MODEL"),
                os.getenv("RETAIL_OPENAI_API_KEY"),
                timeout,
            )

    def __call__(self, text, prefs, focus, rid):
        headers = {"Content-Type": "application/json", "X-Request-ID": rid}
        payload = dict(text=text, preferences=prefs, focus=focus)
        if self.mode == "openai":
            if self.key:
                headers["Authorization"] = "Bearer " + self.key
            payload = dict(
                model=self.model,
                stream=False,
                temperature=0,
                max_tokens=512,
                messages=edit_messages(text, focus),
            )
            if os.getenv("RETAIL_JSON_MODE", "1") == "1":
                payload["response_format"] = {"type": "json_object"}
        req = Request(self.url, headers=headers, data=json.dumps(payload).encode())
        try:
            with self.requester(req, timeout=self.timeout) as r:
                data = json.loads(r.read(1048576))
            if self.mode == "veadk":
                return parse_edit(data["edit"]), Usage.model_validate(data["usage"]).model_dump()
            output = data["choices"][0]["message"]["content"]
            if not isinstance(output, str):
                raise ValueError("missing model text")
            obj = json.loads(output.strip().removeprefix("```json").removesuffix("```").strip())
            tokens = data.get("usage") or {}
            usage = Usage(
                prompt_tokens=tokens.get("prompt_tokens"),
                completion_tokens=tokens.get("completion_tokens"),
            )
            return parse_edit(obj), usage.model_dump()
        except (HTTPException, KeyError, IndexError, TypeError, AttributeError) as exc:
            raise ValueError("模型响应不完整") from exc
