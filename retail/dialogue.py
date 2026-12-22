"""Small, auditable Chinese grammar. No text or model call can authorize a write."""

import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Pressure = Annotated[int, Field(strict=True, ge=1, le=99)]
PressureList = Annotated[list[Pressure], Field(min_length=1, max_length=8)]
Payment = Literal["gift_card", "credit_card"]
CPU = Literal[3, 5, 7, 9]


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)


class Preferences(Payload):
    pressures: PressureList | None = None
    min_cpu: CPU | None = None
    payment: Payment | None = None


class Edit(Preferences):
    action: Literal["edit", "clear", "repeat", "clarify", "handoff", "explain"] = "edit"
    remove_coffee: bool = False
    remove_laptop: bool = False
    focus: Literal["coffee", "laptop", "both"] | None = None

    @model_validator(mode="after")
    def unambiguous(self):
        if (self.remove_coffee and self.pressures) or (self.remove_laptop and self.min_cpu):
            raise ValueError("同一商品不能同时移除和添加")
        if self.action != "edit" and any(self.model_dump(exclude={"action"}).values()):
            raise ValueError("商品修改不能与其他操作混用")
        return self


def apply_edit(prefs, edit):
    merged = prefs | edit.model_dump(include=set(Preferences.model_fields), exclude_none=True)
    if edit.remove_coffee:
        merged["pressures"] = None
    if edit.remove_laptop:
        merged["min_cpu"] = None
    return merged


REMOVE = r"(?:不(?:想|用|要|再|必|打算|需要)?换|先不[要改动了]|去掉|移除|删[除掉]?|取消|算了|别动|不动|不要动|拿掉|留着原|继续用旧|还是用旧|用原来|不要更换|暂不更换|撤[回销]|保留原)"
COFFEE = r"咖啡(?:机)?|意式机|coffee"
LAPTOP = r"(?:笔记本(?:电脑)?|电脑|本子|laptop)"


def removed(text, product):
    return bool(
        re.search(
            rf"(?:{product})(?:这件|就|先|暂时|还是|也|我|想|的|那件|换货|那台|暂且|从清单上|从清单中|从清单里|从列表中)*{REMOVE}|{REMOVE}(?:这台|那台|这件|那件|我的)?(?:{product})",
            text,
        )
    )


def parse(text, prefs, focus=None):
    text = re.sub(r"\s+", "", text.lower()).replace("，", ",").replace("、", ",")
    text = re.sub(
        r"[一二三四五六七八九](?=巴|bar)",
        lambda m: str("零一二三四五六七八九".index(m.group())),
        text,
    )
    if re.search(
        r"(?:两[样件]|全部|全都|都)(?:都|全|部|先)*(?:算了|撤回|取消|不换)|(?:清单|全部)清空|清空(?:清单|全部)",
        text,
    ):
        return Edit(action="clear")
    # A fallback clause is conditional on inventory, not an immediate removal.
    text = re.sub(
        r"(?:如果|要是|若)?(?:都|全|这些都)(?:没有|没货|不行|找不到|无货)(?:的话)?[,]?(?:那|就)?(?:咖啡机)?(?:就)?不换(?:咖啡机)?了?",
        "",
        text,
    )
    if re.search(
        "转人工|人工客服|退货|退款|取消订单|物流|换成相机|退钱|台灯|吸尘器|挂钟|改地址", text
    ):
        return Edit(action="handoff")
    if re.search(
        r"^(?:都|全部|全|两件都|两件全|我都|先都|我)?(?:不换了?|算了|取消换货|撤回全部|清空|取消|先不换|暂时不换)[。！!]*$",
        text,
    ):
        return Edit(action="clear")
    if re.search(r"(?:都|全部)(?:先)?不换", text):
        return Edit(action="clear")
    if re.fullmatch(
        r"(?:请|我)?(?:确认(?:提交|换货|两件都换)?|好的?|可以|提交|是的?|yes|立即提交|都换|直接办)[。!！]*",
        text,
    ):
        return Edit(action="explain")
    if re.fullmatch(
        r"(?:请|再|重新|帮我|查一下|看一下|看看|给我|一共|总共|合计)*(?:报价|算一下|预览|查询|总额|差价|还差多少|多少钱|要补多少钱|要补多少|总差价(?:是多少|多少)?|再试一次|再试试|重试|库存恢复了)[呢吗?？。！!]*",
        text,
    ):
        return Edit(action="repeat")
    coffee = bool(re.search(COFFEE, text))
    laptop = bool(re.search(LAPTOP, text))
    drop_c = removed(text, COFFEE) or bool(re.search(rf"只(?:想)?换(?:{LAPTOP})", text))
    drop_l = removed(text, LAPTOP) or bool(re.search(rf"只(?:想)?换(?:{COFFEE})", text))
    if re.search("咖啡(?:机|的)?.{0,6}(?:继续用旧|留着原来|拿掉|不更换)", text):
        drop_c = True
    cpu = re.search(r"i([3579])(?!\d)", text)
    if re.search(
        r"(?:不要|别用|别刷|不用|不想用|取消|不选)(?:礼品卡|信用卡)|(?:礼品卡|信用卡)(?:不要|不用)",
        text,
    ):
        if not re.search(r"(?:改用|改刷|改走|换成|使用|走)(?:信用卡|礼品卡)", text):
            return Edit(action="clarify")
    pay = re.search(r"(?:改用|改刷|改走|改成|换成|使用|走)(礼品卡|信用卡)", text) or re.search(
        r"(礼品卡|礼卡|信用卡|原卡)", text
    )
    payment = ("gift_card" if "礼" in pay[1] else "credit_card") if pay else None
    # Numbers in capacities, prices, order IDs, CPUs and memory sizes aren't pressures.
    clean = re.sub(r"#?w\d+|i\d+|\d+(?:\.\d+)?(?:升|l|元|美元|gb|tb|英寸)|\d+\.\d+", "", text)
    values = re.findall(r"(?<![\d.])([1-9]\d?)(?![\d.])", clean)
    pressures = None
    if values and not drop_c and (coffee or re.search("bar|压力|巴", text) or focus == "coffee"):
        pressures = list(dict.fromkeys(map(int, values)))
        if len(pressures) > 8:
            return Edit(action="clarify")
    if re.search(
        r"不要(?:i\d|\d+)|不低于\d+bar|最高|最多|以内|预算|不超过|不能高于|必须是|只要i[357]|只换i[357]|英寸|内存|颜色|\d+(?:\.\d+)?(?:gb|tb)|手动|全自动|半自动",
        text,
    ):
        return Edit(action="clarify")
    if re.search(r"(?<![\d.])(?!1\.5(?:升|l))\d+(?:\.\d+)?(?:升|l)", text):
        return Edit(action="clarify")
    need_coffee = coffee and not drop_c and not pressures and not prefs.get("pressures")
    need_laptop = laptop and not drop_l and not cpu and not prefs.get("min_cpu")
    wait_for = (
        "both"
        if need_coffee and need_laptop
        else "coffee"
        if need_coffee
        else "laptop"
        if need_laptop
        else None
    )
    if drop_c or drop_l or payment or cpu or pressures or wait_for:
        return Edit(
            pressures=pressures,
            min_cpu=int(cpu[1]) if cpu and not drop_l else None,
            payment=payment,
            remove_coffee=drop_c,
            remove_laptop=drop_l,
            focus=wait_for,
        )
    if (coffee and prefs.get("pressures")) or (laptop and prefs.get("min_cpu")):
        return Edit(action="repeat")
    return Edit(action="clarify")


def clarification(focus):
    if focus == "coffee":
        return "咖啡机保留原容量和类型。您希望按什么顺序查找压力？例如“8 bar，没有就看 9、7”。"
    if focus == "laptop":
        return "笔记本至少需要哪款处理器？例如“最便宜的 i7 或更高配置”。"
    if focus == "both":
        return "请告诉我咖啡机的压力偏好，以及笔记本的最低处理器要求。"
    return "我还不能确定您的选择，已暂停确认。请明确说明要调整的商品、规格和付款方式。"
