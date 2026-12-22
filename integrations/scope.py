"""Track conditional product subsets across English turns without task IDs or reference data."""

import re

PRODUCTS = {
    "Espresso Machine": r"\b(?:coffee(?: machine)?|espresso(?: machine)?)\b",
    "Laptop": r"\b(?:laptop|notebook|computer)s?\b",
    "Desk Lamp": r"\b(?:desk )?lamps?\b",
    "Water Bottle": r"\b(?:water )?bottles?\b",
    "Cycling Helmet": r"\b(?:cycling )?helmets?\b",
    "Tea Kettle": r"\b(?:tea )?kettles?\b",
}

CONDITIONAL = re.compile(
    r"\b(?:if|when|once|upon|at|on|after|should|before|during|for)\b[^.!?\n]{0,70}?\b(?:confirm\w*|approv\w*|check\s*out|finaliz\w*|authoriz\w*|submit\w*|placing)\b[^.!?\n]*",
    re.I,
)


def mentioned(text):
    return {name for name, pattern in PRODUCTS.items() if re.search(pattern, text, re.I)}


def reconcile(state, text):
    """Return a scope question while unresolved. A generic 'yes' cannot choose a subset."""
    known = set(state.get("scope_items", [])) or set(state["goal"])
    known.update(mentioned(text))
    state["scope_items"] = sorted(known)
    clauses = list(CONDITIONAL.finditer(text))
    for clause in clauses:
        conditional = mentioned(clause[0])
        if not conditional:
            start = max(text.rfind(c, 0, clause.start()) for c in ".!?\n") + 1
            conditional = mentioned(text[start : clause.start()])
        if conditional and conditional < known:
            state.update(
                scope_wait=True,
                chosen=None,
                pending=None,
                approval=None,
                conditional_items=sorted(conditional),
            )
    if state.get("scope_wait"):
        names = mentioned(text)
        state.update(pending=None, approval=None)
        simple = not clauses and not re.search(
            r"\b(?:if|when|maybe|except|not|no|skip|remove|keep|without|don't|or|but)\b|\?",
            text,
            re.I,
        )
        if (
            simple
            and names
            and names < known
            and (
                re.search(r"\b(?:only|just|exchange|replace|want|choose)\b", text, re.I)
                or len(text.split()) <= 4
            )
        ):
            state.update(chosen=sorted(names), scope_wait=False)
        elif (
            simple
            and (not names or names == known)
            and re.search(r"\b(?:both|all)\b", text, re.I)
            and not re.search(r"\b(?:only|just)\b", text, re.I)
        ):
            state.update(chosen=sorted(known), scope_wait=False)
        else:
            candidates = ", ".join(state.get("conditional_items", []))
            return (
                f"You mentioned {', '.join(sorted(known))}, then {candidates} at confirmation. "
                "Before I prepare a new quote, please confirm the final scope. "
                f"Do you want all items, or only {candidates}? Please answer 'all items' or 'only' with the product names."
            )
    elif state.get("chosen") and mentioned(text) - set(state["chosen"]):
        state.update(scope_wait=True, chosen=None, pending=None, approval=None)
        return "Please name the complete revised list of products before I quote again."
    return None


def restrict(history, state):
    if state.get("chosen"):
        for name, pattern in PRODUCTS.items():
            if name not in state["chosen"]:
                history = re.sub(pattern, "", history, flags=re.I)
        # The old goal must not merge an excluded item back in.
        state["goal"] = {k: v for k, v in state["goal"].items() if k in state["chosen"]}
    return history
