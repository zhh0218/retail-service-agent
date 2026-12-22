"""Session state machine. Every operation runs under the store's write lock."""

from copy import deepcopy
from datetime import datetime, timezone
from uuid import uuid4

from .dialogue import Preferences, apply_edit, clarification
from .catalog import DATA
from .pricing import cards, describe, quote


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def fresh(sid=None, version=0, generation=0):
    return dict(
        session_id=sid or uuid4().hex,
        revision=0,
        generation=generation,
        verified=False,
        order=None,
        customer=None,
        payments=[],
        version=version,
        preferences=Preferences().model_dump(),
        preview=None,
        receipt=None,
        writes=0,
        messages=[],
        events=[],
        focus=None,
        handoff=False,
        unavailable=[],
        low_balance=False,
    )


def speak(state, text, role="assistant"):
    state["messages"] = (state["messages"] + [dict(role=role, text=text, at=now())])[-60:]


class Problem(Exception):
    def __init__(self, status, code, message):
        self.status, self.code, self.message = status, code, message
        super().__init__(message)


def verify(state, identity):
    user = DATA["user"]
    ok = (
        identity.email.casefold() == user["email"].casefold()
        if identity.email
        else identity.first_name.casefold() == user["name"]["first_name"].casefold()
        and identity.last_name.casefold() == user["name"]["last_name"].casefold()
        and identity.zip == user["zip"]
    )
    if not ok or DATA["order"]["user_id"] != user["user_id"]:
        raise Problem(403, "identity", "核验失败。请检查模拟顾客的邮箱或姓名和邮编。")
    if state["verified"]:
        return
    state.update(
        verified=True,
        customer=dict(**user["name"], user_id=user["user_id"]),
        order=deepcopy(DATA["order"]),
        payments=cards(user, False),
    )
    welcome(state)


def welcome(state):
    speak(
        state,
        f"您好，{state['customer']['first_name']}！已找到签收订单 {state['order']['order_id']}，共 {len(state['order']['items'])} 件商品。您想先换哪一件？",
    )


def require_verified(state):
    if not state["verified"]:
        raise Problem(403, "unverified", "请先核验模拟顾客身份。")
    if (
        state["order"]["user_id"] != state["customer"]["user_id"]
        or state["customer"]["user_id"] != DATA["user"]["user_id"]
        or state["order"]["order_id"] != DATA["order"]["order_id"]
    ):
        raise Problem(403, "ownership", "该订单不属于当前顾客。")


def require_open(state):
    require_verified(state)
    if state["receipt"] or state["order"]["status"] != "delivered":
        raise Problem(409, "closed", "此订单无法再次申请换货。请查看回执或重置演示。")


def reset(state):
    require_verified(state)
    user, revision = state["customer"], state["revision"]
    state.update(fresh(state["session_id"], state["version"] + 1, state["generation"] + 1))
    state.update(
        revision=revision,
        verified=True,
        customer=user,
        order=deepcopy(DATA["order"]),
        payments=cards(DATA["user"], False),
    )
    welcome(state)


def current_quote(state):
    return quote(
        DATA["user"],
        state["order"],
        DATA["products"],
        state["preferences"],
        state["version"],
        state["unavailable"],
        state["low_balance"],
    )


def invalidate(state):
    state.update(version=state["version"] + 1, preview=None, focus=None, handoff=False)


def reprice(state, prefs, focus=None):
    state["preferences"] = prefs
    state["focus"] = focus
    if focus:
        speak(state, clarification(focus))
    elif not (prefs.get("pressures") or prefs.get("min_cpu")):
        speak(state, "当前清单为空，订单未修改。可以继续添加咖啡机或笔记本电脑。")
    else:
        state["preview"] = current_quote(state)
        speak(state, describe(state["preview"]))


def preview(state, order_id, prefs):
    require_open(state)
    if order_id != state["order"]["order_id"]:
        raise Problem(403, "ownership", "该订单不属于本次已核验的换货范围。")
    invalidate(state)
    speak(state, "按新的商品和付款条件重新报价。", "user")
    reprice(state, prefs)


def message(state, text, edit, failed=False):
    require_open(state)
    speak(state, text, "user")
    if edit.action == "explain":
        speak(state, "没有提交。请先核对换货清单，再点击“确认换货”完成明确授权。")
        return
    previous_focus = state["focus"]
    invalidate(state)
    if edit.action == "clear":
        state["preferences"] = Preferences().model_dump()
        speak(state, "已撤回整份预览，原订单没有改变。")
    elif edit.action == "handoff":
        state["handoff"] = True
        speak(state, "已暂停当前申请。此请求需要人工协助，演示中仅标记转人工，没有联系真实客服。")
    elif edit.action == "clarify":
        state["focus"] = previous_focus
        speak(
            state,
            "模型解析失败，已暂停确认。您仍可通过清单编辑条件。"
            if failed
            else clarification(previous_focus),
        )
    else:
        prefs = apply_edit(state["preferences"], edit)
        focus = edit.focus
        if previous_focus in ("both", "coffee") and not (prefs["pressures"] or edit.remove_coffee):
            focus = "coffee"
        if previous_focus in ("both", "laptop") and not (prefs["min_cpu"] or edit.remove_laptop):
            focus = "both" if focus == "coffee" else "laptop"
        reprice(state, prefs, focus)


def simulate(state, action):
    require_open(state)
    if action == "stockout":
        if not state["preview"] or not state["preview"]["lines"]:
            raise Problem(409, "no_item", "请先生成有匹配商品的预览。")
        sku = state["preview"]["lines"][0]["new_item_id"]
        if sku not in state["unavailable"]:
            state["unavailable"].append(sku)
    elif action == "low_balance":
        state["low_balance"] = True
    else:
        state.update(low_balance=False, unavailable=[])
    state["payments"] = cards(DATA["user"], state["low_balance"])


def confirm(state, version, request_id):
    require_verified(state)
    prior = state["receipt"]
    if prior and prior["version"] == version:
        return "replay"
    require_open(state)
    plan = state["preview"]
    if not plan or plan["version"] != version:
        raise Problem(409, "stale", "该版本已失效，请查看最新清单。")
    if not plan["can_confirm"]:
        raise Problem(409, "blocked", "当前清单还不能提交，请先处理提示。")
    current = current_quote(state)
    if current != plan:
        if any(i["new_item_id"] in state["unavailable"] for i in plan["lines"]):
            note = "所选规格刚刚缺货。请重新报价或移除该件，不会自动换款。"
        elif current["issues"]:
            note = " ".join(current["issues"])
        else:
            note = "报价条件有变，请重新报价后再确认。"
        invalidate(state)
        speak(state, "申请未提交，旧预览已失效。" + note)
        raise Problem(409, "changed", note)
    order = state["order"]
    order.update(
        status="exchange requested",
        exchange_items=sorted(i["old_item_id"] for i in plan["lines"]),
        exchange_new_items=sorted(i["new_item_id"] for i in plan["lines"]),
        exchange_payment_method_id=plan["payment_method_id"],
        exchange_price_difference=plan["total_cents"] / 100,
    )
    state["receipt"] = dict(
        request_id=request_id,
        at=now(),
        version=version,
        order_id=order["order_id"],
        lines=plan["lines"],
        total_cents=plan["total_cents"],
        payment_method_id=plan["payment_method_id"],
        payment_label=plan["payment_label"],
        status=order["status"],
    )
    state.update(writes=1, preview=None)
    speak(state, f"确认清单 v{version}，已列全所有换货商品。", "user")
    speak(state, "已提交换货申请。该订单不能再次换货。这里只记录模拟申请，没有扣款或发送邮件。")
    return "applied"
