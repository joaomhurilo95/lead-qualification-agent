"""Safety rules: checked by code after every answer, so the model cannot talk its way around them.

A rule reads as a sentence: when [column] [comparison] [value], the answer [must be | cannot be] [label].
Besides the columns of the lead, a rule can use the yes or no questions that the agent answers.
"""
COMPARISONS = {
    "is less than": lambda content, value: float(content) < float(value),
    "is more than": lambda content, value: float(content) > float(value),
    "is one of": lambda content, value: normalize(content) in split_list(value),
    "is not one of": lambda content, value: normalize(content) not in split_list(value),
}
NUMBER_COMPARISONS = ("is less than", "is more than")
IS_EMPTY = "is empty"
EFFECTS = ("must be", "cannot be")


def normalize(content) -> str:
    return str(content).strip().lower()


def split_list(value: str) -> list[str]:
    return [normalize(item) for item in str(value).split(",")]


def rule_as_sentence(rule: dict) -> str:
    column = rule["column"].replace("_", " ")
    condition = rule["comparison"] if rule["comparison"] == IS_EMPTY else f"{rule['comparison']} {rule['value']}"
    return f"when {column} {condition}, the answer {rule['effect']} {rule['label']}"


def rule_applies(rule: dict, facts: dict) -> bool:
    """An empty cell, or a question without an answer, only matters to the rules that look for it."""
    content = facts.get(rule["column"])
    if rule["column"] == "already_customer":
        content = "yes" if content else "no"
    if rule["comparison"] == IS_EMPTY:
        return rule["column"] in facts and content in (None, "")
    return content not in (None, "") and COMPARISONS[rule["comparison"]](content, rule["value"])


def find_forbidden_labels(rules: list[dict], facts: dict) -> dict:
    """The labels that the facts forbid, each one with the rule."""
    return {rule["label"]: rule for rule in reversed(rules) if rule["effect"] == "cannot be" and rule_applies(rule, facts)}


def find_required_rule(rules: list[dict], facts: dict) -> dict | None:
    """The rule that decides the label. The order matters: the first one that applies wins."""
    forbidden_labels = find_forbidden_labels(rules, facts)
    decisive_rules = (rule for rule in rules if rule["effect"] == "must be" and rule["label"] not in forbidden_labels and rule_applies(rule, facts))
    return next(decisive_rules, None)


def find_broken_rule(rules: list[dict], facts: dict, label: str) -> str | None:
    """The rule that the answer breaks, as a sentence. None when the answer follows all of them."""
    required_rule = find_required_rule(rules, facts)
    if required_rule and label != required_rule["label"]:
        return rule_as_sentence(required_rule)
    forbidden_labels = find_forbidden_labels(rules, facts)
    return rule_as_sentence(forbidden_labels[label]) if label in forbidden_labels else None
