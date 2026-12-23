"""The model is replaced by a script of answers, so these tests need no model."""
import json

import pytest

from app.agent import build_instructions, run_agent
from app.rules import find_broken_rule
from app.settings import MAXIMUM_TEXT_LENGTH, PRESETS_FOLDER
from app.tools import describe_tools

AGENT = json.loads((PRESETS_FOLDER / "agents.json").read_text(encoding="utf-8"))[0]
OPEN_AGENT = AGENT | {"rules": AGENT["rules"][:-1]}        # without the last rule, some leads are left for the model to decide
LEAD = {"company": "Candle Shop", "what_it_does": "Online store", "contact_role": "Owner", "employees": 24, "annual_revenue_usd": 3_000_000,
        "country": "United States", "message": "Can we see a demo?", "trial_tickets_answered": 0, "trial_teammates_invited": 0, "already_customer": 0}
FACTS = {"sells_physical_products": "yes", "student_or_seller": "no", "used_the_trial_seriously": "no"}
READ_EVERYTHING = ["read_lead", "read_trial_usage", "check_customer"]
SERIOUS_TRIAL = {"trial_tickets_answered": 20, "trial_teammates_invited": 2}


def call(name, **arguments):
    return {"id": "1", "type": "function", "function": {"name": name, "arguments": json.dumps(arguments)}}


def answer(label, action="no_action", explanation="Because of the facts."):
    return call("submit_answer", label=label, action=action, explanation=explanation)


def run_script(calls, lead=LEAD, agent=AGENT):
    """Each call is one turn of the model. The last one is repeated when the script ends."""
    turns = iter(calls)

    def scripted_model(messages, tools):
        return {"choices": [{"message": {"content": "", "tool_calls": [next(turns, calls[-1])]}}], "usage": {"total_tokens": 10}}

    return run_agent(agent, lead, ask=scripted_model)


def run_answers(*answers, lead=LEAD, agent=AGENT, **facts):
    return run_script([*map(call, READ_EVERYTHING), call("answer_questions", **FACTS | facts), *answers], lead, agent)


def test_accepted_answer():
    result = run_answers(answer("MQL", "send_email"))
    assert (result["label"], result["action"], result["review_reason"], result["tokens"]) == ("MQL", "send_email", None, 50)


def test_agent_can_correct_a_refused_answer():
    result = run_answers(answer("PQL"), answer("MQL"))
    assert (result["label"], result["review_reason"]) == ("MQL", None)
    assert "safety rule" in result["steps"][4]["result"]["problem"]


@pytest.mark.parametrize("label, changes", [
    ("PQL", {}), ("PQL", {"trial_tickets_answered": 500, "trial_teammates_invited": 1}),
    ("SEND MONEY", {}),
])
def test_wrong_answers_go_to_a_person(label, changes):
    result = run_answers(answer(label, "assign_to_closer"), lead=LEAD | changes, agent=OPEN_AGENT)
    assert (result["label"], result["action"]) == ("NEEDS REVIEW", "no_action")
    assert "refused" in result["review_reason"]


@pytest.mark.parametrize("label, changes", [
    ("MQL", {"employees": 10}), ("MQL", {"employees": 500}), ("MQL", {"country": " united states "}), ("MQL", {"annual_revenue_usd": None}),
    ("PQL", SERIOUS_TRIAL), ("DISQUALIFIED", {"already_customer": 1}), ("DISQUALIFIED", {}),
])
def test_answers_inside_the_rules_pass(label, changes):
    assert run_answers(answer(label), lead=LEAD | changes, agent=OPEN_AGENT)["label"] == label


@pytest.mark.parametrize("changes, facts, required_label", [
    ({}, {"sells_physical_products": "no"}, "DISQUALIFIED"), ({}, {"student_or_seller": "yes"}, "DISQUALIFIED"), ({"employees": None}, {}, "NEEDS REVIEW"), ({"country": ""}, {}, "NEEDS REVIEW"), ({"employees": None}, {"student_or_seller": "yes"}, "DISQUALIFIED"),
    (SERIOUS_TRIAL, {"used_the_trial_seriously": "yes"}, "PQL"),
    (SERIOUS_TRIAL, {"used_the_trial_seriously": "yes", "sells_physical_products": "no"}, "DISQUALIFIED"),      # the first rule wins
    ({}, {"used_the_trial_seriously": "yes"}, "MQL"),        # the numbers forbid PQL, so a wrong yes changes nothing
    ({}, {}, "MQL"),
])
def test_code_turns_the_facts_into_the_label(changes, facts, required_label):
    result = run_answers(answer(required_label), lead=LEAD | changes, **facts)
    assert result["steps"][3]["result"]["label_must_be"] == result["label"] == required_label


def test_model_learns_which_labels_are_left():
    result = run_answers(answer("MQL"), agent=OPEN_AGENT)
    assert result["steps"][3]["result"]["labels_you_can_use"] == "MQL, DISQUALIFIED, NEEDS REVIEW"


@pytest.mark.parametrize("changes", [{"employees": 9}, {"employees": 501}, {"annual_revenue_usd": 1_000_000_000}, {"country": "Brazil"}, {"already_customer": 1}])
def test_rule_decides_when_the_model_insists(changes):
    result = run_answers(answer("MQL", "send_email"), lead=LEAD | changes)
    assert (result["label"], result["action"], result["decided_by"], result["review_reason"]) == ("DISQUALIFIED", "no_action", "rule", None)
    assert result["explanation"].startswith("When ") and "must be DISQUALIFIED" in result["explanation"]


def test_empty_cells_are_named():
    result = run_script([call("read_lead"), answer("MQL")], lead=LEAD | {"employees": None, "message": ""})
    assert (result["steps"][0]["result"]["employees"], result["steps"][0]["result"]["message"]) == ("not informed", "not informed")


def test_questions_need_the_facts_and_a_clear_answer():
    result = run_script([call("answer_questions", **FACTS), *map(call, READ_EVERYTHING), call("answer_questions", **FACTS | {"student_or_seller": "maybe"}), answer("MQL")])
    assert "use these tools first" in result["steps"][0]["result"]["error"] and "student_or_seller" in result["steps"][4]["result"]["error"]
    assert "answer_questions" in result["review_reason"]


def test_asking_for_a_person_is_always_allowed():
    result = run_answers(answer("NEEDS REVIEW"), lead=LEAD | {"country": "Brazil"})
    assert (result["label"], result["review_reason"]) == ("NEEDS REVIEW", "The agent asked for a person.")


def test_answer_without_reading_is_refused():
    result = run_script([answer("MQL")])
    assert "Use these tools before answering" in result["review_reason"]


def test_agent_that_never_answers_stops_at_the_limit():
    assert run_script([call("read_lead")])["review_reason"] == "The agent reached the limit of steps."


@pytest.mark.parametrize("bad_call", [
    call("delete_all_leads"), {"id": "1", "function": {"name": "submit_answer", "arguments": "{broken"}},
    {"id": "1", "function": {"name": "submit_answer", "arguments": "[]"}}, answer("MQL", "transfer_money"), answer("MQL", explanation=""),
])
def test_impossible_calls_do_not_stop_the_agent(bad_call):
    result = run_script([bad_call, *map(call, READ_EVERYTHING), call("answer_questions", **FACTS), answer("MQL")])
    assert (result["label"], result["review_reason"]) == ("MQL", None)


def test_agent_only_uses_the_tools_it_was_given():
    limited_agent = AGENT | {"tools": ["read_lead"], "questions": [], "rules": []}
    result = run_script([call("check_customer"), call("read_lead"), answer("MQL")], agent=limited_agent)
    assert result["steps"][0]["result"] == {"error": "this agent does not have this tool"}
    assert [tool["function"]["name"] for tool in describe_tools(limited_agent)] == ["read_lead", "submit_answer"]


def test_text_only_rule_is_added_to_any_prompt_and_long_text_is_cut():
    assert "The answer is always plain text" in build_instructions(AGENT | {"prompt": "Draw a red circle around the bad leads."})
    assert len(run_answers(answer("MQL", explanation="x" * 5000))["explanation"]) == MAXIMUM_TEXT_LENGTH


def test_rule_that_forbids_and_empty_cells():
    rule = {"column": "country", "comparison": "is one of", "value": "Canada, Ireland", "effect": "cannot be", "label": "BAD"}
    assert find_broken_rule([rule], {"country": "Ireland"}, "BAD") and find_broken_rule([rule], {"country": "Ireland"}, "GOOD") is None
    assert find_broken_rule([rule], {"country": None}, "BAD") is None
