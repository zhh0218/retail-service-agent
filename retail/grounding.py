"""Transaction-critical text evidence, independent of the proposal channel."""

import re
from decimal import Decimal
from unicodedata import normalize
from uuid import uuid4

from .dialogue import apply_edit, parse

LABELS = {
    "min_cpu": "处理器或电脑去留",
    "pressures": "压力或咖啡机去留",
    "payment": "付款方式",
    "action": "操作",
    "ram": "内存",
    "capacity": "容量",
    "budget": "预算",
    "split": "拆分支付",
    "spec": "附加规格",
    "quantity": "数量",
    "scope": "商品范围",
    "unclear": "未识别的要求",
    "provider": "解析失败",
}
HARD = {
    "ram": r"内存|运存|[0-9一二三四五六七八九十百]+(?:gb|g(?![a-z])|吉)|\bram\b",
    "budget": r"上限|预算|不[能得]?超过|最多|以内|低于.{0,6}(?:元|块|刀)|(?:补|付|花|差价).{0,6}(?:美元|美金|元|块钱|刀)|[$￥]\s*\d",
    "split": r"各付|各出|均摊|平摊|一半|分[两二多2]笔|分[开摊次]付|拆[单分]|组合支?付|混合支付|两张卡|分期|分别[刷付]",
    "spec": r"固态|显卡|独显|cpu型号|分辨率|电池|续航|触屏|带保温|带磨豆|带奶泡|磨豆器|奶泡器|奶泡棒|芯片|处理器代数|材质|材料|质地|不锈钢|塑料|塑胶|陶瓷|玻璃|木质|实木|纯铜|全铜|合金|铝制|金属|钛钢|食品级|硅胶|无铅|外壳|内胆|机身|涂层|品牌|功率|电压|产地|型号必须|硬盘|存储|屏幕|尺寸|英寸|颜色|[银黑白红蓝粉金绿灰紫棕]色|核数|手动|全自动|半自动|非胶囊|不要胶囊|寿命|保修|重量|[0-9]+(?:tb|寸|kg)|只[要换]i[357](?!\d)|不要i\d|不是i\d|(?:最高|不低于|至少)\d+(?:bar|巴)|(?:bar|巴)(?:及)?(?:以上|以下)",
    "quantity": r"买一送一|一换二|[两二三四五六七八九十2-9]台|数量|多换一|再加一台|两份|三件|[3-9]件",
    "scope": r"原卡|其他卡|尾号|借记卡|支付宝|微信支付|paypal|现金|储蓄卡|银行卡尾号|他人订单|别人的订单",
}
SOURCE = {
    "pressures": r"咖啡|压力|bar|[八九七六五四三二一\d]巴",
    "min_cpu": r"电脑|笔记本|处理器|i[3579]|本子",
    "payment": r"礼卡|礼品卡|信用卡|原卡",
}


def unsupported(text, order):
    t = re.sub(r"\s+", "", normalize("NFKC", text).lower())
    issues = [k for k, pattern in HARD.items() if re.search(pattern, t)]
    capacity = next(
        (
            i["options"].get("capacity", "").lower()
            for i in order["items"]
            if i["name"] == "Espresso Machine"
        ),
        "",
    )
    # Decimal values can be checked exactly. Unparsed quantities fail closed.
    units = r"毫升|公升|升|ml|l(?![a-z])|cc|lit(?:er|re)s?"
    quantity = r"[\d.〇零点半一两二三四五六七八九十百千万]+"
    for amount, unit in re.findall(rf"({quantity})({units})", t):
        if not re.fullmatch(r"\d+(?:\.\d+)?", amount):
            issues.append("capacity")
            break
        scale = 1000 if unit in ("毫升", "ml", "cc") else 1
        if not capacity.endswith("l") or Decimal(amount) != Decimal(capacity[:-1]) * scale:
            issues.append("capacity")
    if re.search(
        r"(?:容量|水箱|储水|容积).{0,6}(?:增加|大|小|减|至少|以上|以下|低于|改为|换成)|大容量|大水箱|小水箱|升半|升多|升以上|升以下",
        t,
    ):
        issues.append("capacity")
    if (
        "礼品卡" in t
        and "信用卡" in t
        and not re.search("改用|改刷|改走|换成|别刷|不要用|不用|不够|不足|不行|否则|不可以", t)
    ):
        issues.append("split")
    if re.search(r"(礼品卡|信用卡).{0,8}(不够|不足|不行|否则|不可以).{0,8}(信用卡|礼品卡)", t):
        issues.append("payment")
    if re.search(
        r"(?:不用|别用|不要|不是|不能用|不接受|拒绝)(?:再|用|选|刷|走)?(?:礼品卡|信用卡)", t
    ) and not ("信用卡" in t and "礼品卡" in t):
        issues.append("payment")
    if re.search(
        r"(?:别办|别换|暂停|等一下|先等等|不要提交|先不办|稍等|停下|别提交|别确认|先不确认|再想想)",
        t,
    ):
        issues.append("action")
    if re.search(r"(?:[0-9]+\.[0-9]+|[0-9]{3,}|[十百][一二三四五六七八九]?)(?:巴|bar)", t):
        issues.append("pressures")
    if re.search(
        r"(?:(?:cpu|处理器).{0,6}(?:锐龙|ryzen|r[3579]|m[12345]|amd|ultra)|锐龙|ryzen|酷睿ultra)", t
    ):
        issues.append("min_cpu")
    if len(set(re.findall(r"i(\d+)", t))) > 1:
        issues.append("min_cpu")
    if re.search(
        r"i(?![3579](?!\d))\d+|不[想要]?(?:用|选|刷)(?:礼品卡|信用卡)(?!.*(?:信用卡|礼品卡))", t
    ):
        issues.append("unclear")
    if (
        any(
            re.search("必须|只接受|一定要|务必|绝不|只能|限定|不得|不能低于|只限|仅限", part)
            and not re.search(r"i[3579]|bar|巴|礼品卡|信用卡", part)
            for part in re.split("[,。;!?、]", t)
        )
        and not issues
    ):
        issues.append("unclear")
    return list(dict.fromkeys(issues))


def fragment(text, key):
    parts = [
        m
        for m in re.finditer(r"[^，,。；;！？\n]+", text)
        if re.search(SOURCE.get(key, HARD.get(key, ".")), m.group(), re.I)
    ]
    if not parts or key == "pressures":
        return text
    return text[parts[0].start() : parts[-1].end()]


def diff(prefs, edit):
    if edit.action == "clear":
        return dict.fromkeys(prefs)
    if edit.action != "edit":
        return dict(prefs)
    return apply_edit(prefs, edit)


def block(field, text, reason):
    return dict(id=uuid4().hex, field=field, label=LABELS[field], text=text, reason=reason)


def inspect_turn(state, text, proposal, engine, failed=False):
    """Never repair a contradictory value by silently substituting a guess."""
    prefs = state["preferences"]
    rules = parse(text, prefs, state["focus"])
    hard = unsupported(text, state["order"])
    if re.search(
        r"(?:如果|要是|当|等|到|待|在)?(?:你|客服|我|最后|最终|要|让我|让我点|需要|再次|正式)*(?:确认|提交)(?:时|的时候|那会|环节|前|后|的话).{0,14}(?:咖啡|电脑|笔记本|本子)",
        text,
    ):
        cats = [
            bool(prefs[k] or re.search(SOURCE[k], text, re.I)) for k in ("pressures", "min_cpu")
        ]
        if all(cats):
            hard.append("scope")
    issues = []
    declared = diff(prefs, rules)
    proposed = diff(prefs, proposal)
    basis = "rules"
    if rules.action == "handoff":
        issues.append(block("scope", text, "该要求需要人工处理，已暂停自动报价。"))
    elif rules.action == "clear":
        pass
    elif hard:
        for key in hard:
            issues.append(
                block(key, text, f"{LABELS[key]}条件超出可自动核对的范围，未更改商品或卡种。")
            )
    elif engine != "rules":
        basis = "agreement"
        supplied = proposal.model_dump(exclude_none=True)
        for key, prop in proposed.items():
            explicit = key in supplied or prop != prefs[key]
            if explicit and declared[key] != prop:
                issues.append(
                    block(key, text, f"{LABELS[key]}提议与原话不一致，或变更缺少原文依据。")
                )
        if proposal.action in ("clear", "handoff") and proposal.action != rules.action:
            issues.append(block("action", text, "原话没有明确要求清空清单或转人工。"))
        if not issues and (failed or proposal.action == "clarify" or proposed != declared):
            if not failed and rules.action == "edit" and not rules.focus and declared != prefs:
                basis = "rule_recovery"
            elif rules.action == "repeat":
                basis = "rule_recovery"
            else:
                issues.append(
                    block(
                        "provider" if failed else "unclear",
                        text,
                        "还不能确定本轮修改，请核实后再报价。",
                    )
                )
    if not issues and rules.action == "clarify":
        issues.append(block("unclear", text, "无法把这句话完整转换成支持的换货条件。"))
    accepted = (not issues and not state["blocks"]) or rules.action == "clear"
    final = declared if accepted else prefs
    fields = []
    for key, old in prefs.items():
        if (
            key in [i["field"] for i in issues]
            or old != declared[key]
            or old != proposed[key]
            or re.search(SOURCE[key], text, re.I)
        ):
            fields.append(
                dict(
                    field=key,
                    label=LABELS[key],
                    fragment=fragment(text, key),
                    old=old,
                    proposed=proposed[key],
                    observed=declared[key],
                    final=final[key],
                )
            )
    for item in issues:
        if item["field"] not in prefs:
            fields.append(
                dict(
                    field=item["field"],
                    label=item["label"],
                    fragment=fragment(text, item["field"]),
                    old=None,
                    proposed=None,
                    observed=item["text"],
                    final=None,
                )
            )
    record = dict(
        text=text,
        engine=engine,
        proposal=proposal.model_dump(exclude_none=True),
        extracted=rules.model_dump(exclude_none=True),
        basis="blocked" if not accepted else basis,
        fields=fields,
        issues=issues,
        accepted=accepted,
        provider_failed=failed,
    )
    agreed = basis == "agreement" and rules == proposal and accepted
    return (proposal if agreed else rules), record


def record_review(state, record):
    record["version"] = state["version"]
    state["review"] = record
    state["reviews"] = (state["reviews"] + [record])[-20:]
    if record["accepted"]:
        for field in record["fields"]:
            state["evidence"][field["field"]] = {
                **field,
                "version": state["version"],
                "source": record["basis"],
            }
    retain_blocks(state, record["issues"])


def retain_blocks(state, issues):
    seen = {b["field"]: b for b in state["blocks"]}
    for item in issues:
        if item["field"] not in seen:
            state["blocks"].append(item)
            seen[item["field"]] = item
        else:
            item["id"] = seen[item["field"]]["id"]
