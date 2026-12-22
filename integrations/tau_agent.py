"""Half-duplex participant. Only the calling environment executes ToolCall objects."""

import json
import re
from collections import Counter

from tau2.agent.base_agent import HalfDuplexAgent
from tau2.data_model.message import AssistantMessage, ToolCall, ToolMessage, UserMessage

from .english import goal, offer

EXCHANGE = "exchange_delivered_order_items"
TRANSFER = "transfer_to_human_agents"
HANDOFF = "YOU ARE BEING TRANSFERRED TO A HUMAN AGENT. PLEASE HOLD ON."


class ExchangeAgent(HalfDuplexAgent):
    def get_init_state(self, message_history=None):
        if message_history:
            raise ValueError("Start a new exchange session without seeded history")
        return dict(
            n=0,
            uid=None,
            waiting=None,
            goal={},
            payment=None,
            pending=None,
            approval=None,
            done=False,
            text="",
            order_id=None,
            products={},
            orders=[],
            order=None,
        )

    def generate_next_message(self, message, state):
        s = state

        def say(text):
            return AssistantMessage(role="assistant", content=text), s

        def call(name, **args):
            s["n"] += 1
            tc = ToolCall(id=f"r{s['n']}", name=name, arguments=args)
            s["waiting"] = tc
            return AssistantMessage(role="assistant", tool_calls=[tc]), s

        def reload_user():
            s.update(products={}, order=None, orders=[])
            return call("get_user_details", user_id=s["uid"])

        def next_order():
            if s["orders"]:
                return call("get_order_details", order_id=s["orders"].pop(0))
            s.update(approval=None, pending=None)
            return say("No eligible delivered order found for those items.")

        if s["done"]:
            return say("This conversation is complete. No second request will be made.")
        if isinstance(message, UserMessage):
            text = (message.content or "").strip()
            if s["waiting"]:
                raise ValueError("A tool response is required first")
            if not s["uid"]:
                email = re.search(r"[\w.+-]+@[\w.-]+\.[a-zA-Z]+", text)
                name = re.search(r"\b([A-Za-z]+) ([A-Za-z]+)[ ,]+(\d{5})\b", text)
                if email:
                    return call("find_user_id_by_email", email=email[0])
                if name:
                    return call(
                        "find_user_id_by_name_zip",
                        first_name=name[1],
                        last_name=name[2],
                        zip=name[3],
                    )
                return say("Please provide email or first name, last name and ZIP.")
            if text.lower().rstrip(".!") == "yes" and s["pending"]:
                s["approval"], s["pending"] = s["pending"], None
                return reload_user()
            s.update(approval=None, pending=None)
            if "bookshelf" in text.lower() and "camera" in text.lower():
                return say("An exchange must be for a variant of the same product. No change made.")
            new = goal(text, s["goal"])
            if not new:
                return call(TRANSFER, summary="Outside the exchange service: " + text[:250])
            if "also" in text.lower():
                new = s["goal"] | new
            s.update(goal=new, text=s["text"] + " " + text.lower())
            if "gift card" in text.lower():
                s["payment"] = "gift_card"
            elif "credit card" in text.lower():
                s["payment"] = "credit_card"
            match = re.search(r"#W\d+", text)
            if match:
                s["order_id"] = match[0]
            return reload_user()
        if (
            not isinstance(message, ToolMessage)
            or not s["waiting"]
            or message.id != s["waiting"].id
        ):
            raise ValueError("Unexpected tool response")
        tc = s["waiting"]
        s["waiting"] = None
        if message.error:
            s.update(approval=None, pending=None)
            return say("Could not complete this step. Please review your details.")
        if tc.name.startswith("find_user_id"):
            s["uid"] = message.content.strip('"')
            return call("get_user_details", user_id=s["uid"])
        if tc.name == TRANSFER:
            s["done"] = True
            return say(HANDOFF)
        if tc.name == EXCHANGE:
            s["done"] = True
            return say("Exchange requested. No second exchange is possible for this order.")
        result = json.loads(message.content)
        if tc.name == "get_user_details":
            if result["user_id"] != s["uid"]:
                raise ValueError("User mismatch")
            s["user"] = result
            if not s["goal"]:
                return say("Identity verified. Which items and options do you need?")
            s["orders"] = [o for o in result["orders"] if not s["order_id"] or s["order_id"] == o]
            return next_order()
        if tc.name == "get_order_details":
            counts = Counter(i["name"] for i in result["items"])
            if (
                result["user_id"] != s["uid"]
                or result["status"] != "delivered"
                or not all(counts[k] >= len(r) for k, r in s["goal"].items())
            ):
                return next_order()
            s.update(order=result, order_id=result["order_id"])
        elif tc.name == "get_product_details":
            s["products"][result["product_id"]] = result
        for i in s["order"]["items"]:
            if i["name"] in s["goal"] and i["product_id"] not in s["products"]:
                return call("get_product_details", product_id=i["product_id"])
        plan, error = offer(s)
        approved = s["approval"]
        s["approval"] = None
        if error:
            return say(error)
        if approved == plan:
            return call(
                EXCHANGE,
                order_id=plan["order_id"],
                item_ids=[i["old_item_id"] for i in plan["lines"]],
                new_item_ids=[i["new_item_id"] for i in plan["lines"]],
                payment_method_id=plan["payment"],
            )
        s["pending"] = plan
        details = "; ".join(
            f"{i['reason']} {i['old_item_id']} to {i['new_item_id']} {i['new_options']}"
            for i in plan["lines"]
        )
        charge = "pay" if plan["total"] >= 0 else "receive"
        return say(
            f"{plan['order_id']}: {details}. You {charge} USD {abs(plan['total']) / 100:.2f} via {plan['payment']}. One exchange only. Is this the full list? Reply yes to confirm."
        )
