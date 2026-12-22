"""One constrained model decision. API, prompts and credentials are isolated from extraction."""

import json
import os
from http.client import HTTPException
from urllib.error import URLError
from urllib.request import Request, urlopen

INSTRUCTION = """你是只读换货规划员。根据已核实偏好和每次工具返回的 observations，从 allowed 中挑选唯一一个下一步工具。
order 查原订单，payment 查所选卡，coffee 查指定压力，laptop 查合规最低价。
已缺货的压力列在 missing_pressures，若还有 coffee 可选就查询允许的备选。
余额不足时先用 alternatives 查可询问顾客的其他支付方式。quote 汇总已核对结果并告知用户。handoff 交人工。仅输出 {"choice":"工具名"}。"""


class DecisionModel:
    def __init__(self, url, model, key=None, *, requester=urlopen):
        self.requester = requester
        self.url, self.model, self.key = url, model, key

    @classmethod
    def configured(cls, interpreter):
        base = os.getenv("RETAIL_PLANNER_URL", "").rstrip("/")
        if base:
            if not base.endswith("/chat/completions"):
                base += "/chat/completions"
            return cls(
                base,
                os.getenv("RETAIL_PLANNER_MODEL", "local-qwen"),
                os.getenv("RETAIL_PLANNER_KEY"),
            )
        if getattr(interpreter, "mode", None) == "openai" and getattr(interpreter, "url", None):
            return cls(interpreter.url, interpreter.model, interpreter.key)

    def __call__(self, context, rid, timeout):
        schema = {
            "type": "object",
            "properties": {"choice": {"type": "string", "enum": list(context["allowed"])}},
            "required": ["choice"],
            "additionalProperties": False,
        }
        payload = dict(
            model=self.model,
            temperature=0,
            stream=False,
            max_tokens=32,
            messages=[
                dict(role="system", content=INSTRUCTION),
                dict(role="user", content=json.dumps(context, ensure_ascii=False)),
            ],
            response_format={"type": "json_object", "schema": schema},
        )
        headers = {"Content-Type": "application/json", "X-Request-ID": rid}
        if self.key:
            headers["Authorization"] = "Bearer " + self.key
        try:
            with self.requester(
                Request(self.url, data=json.dumps(payload).encode(), headers=headers),
                timeout=timeout,
            ) as r:
                data = json.loads(r.read(65536))
            usage = data.get("usage") or {}
            tokens = {k: usage.get(k) for k in ("prompt_tokens", "completion_tokens")}
            if any(type(n) is not int or n < 0 for n in tokens.values()):
                raise ValueError("planner requires token metering")
            response = json.loads(data["choices"][0]["message"]["content"])
            return response.get("choice"), tokens
        except URLError as exc:
            if isinstance(exc.reason, TimeoutError):
                raise TimeoutError() from exc
            raise OSError() from exc
        except (HTTPException, KeyError, IndexError, TypeError, AttributeError) as exc:
            raise ValueError("invalid decision response") from exc
