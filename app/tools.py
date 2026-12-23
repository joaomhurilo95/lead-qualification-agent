"""What an agent can do. The tools only read, and only the lead the agent is working on.

The lead is chosen by the code, never by the model, so a message written by a stranger cannot make the
agent look at another lead.
"""
from app.settings import PROFILE_COLUMNS, TRIAL_COLUMNS

NEEDS_REVIEW = "NEEDS REVIEW"
NOT_INFORMED = "not informed"        # clearer than an empty value: with null, the model invented numbers
TOOLS = {
    "read_lead": ("Reads the company, its size, revenue and country, the contact role and the message.",
                  lambda lead: {name: NOT_INFORMED if lead.get(name) in (None, "") else lead[name] for name in PROFILE_COLUMNS}),
    "read_trial_usage": ("Reads how much the company used the free trial.",
                         lambda lead: {name: lead.get(name) or 0 for name in TRIAL_COLUMNS}),
    "check_customer": ("Checks if the company is already a customer.",
                       lambda lead: {"already_customer": bool(lead.get("already_customer"))}),
}
# The agent only suggests one of these. In this demo nothing is sent anywhere.
ACTIONS = {
    "message_sales": "Message the sales team on Slack",
    "assign_to_closer": "Assign to a closer",
    "send_email": "Send an e-mail to the lead",
    "ask_for_information": "Ask the lead for missing information",
    "no_action": "No action",
}


def describe_question(question: dict) -> dict:
    return {"type": "string", "enum": ["yes", "no"], "description": question["question"]}


def describe_tool(name: str, description: str, properties: dict = None) -> dict:
    parameters = {"type": "object", "properties": properties or {}, "required": list(properties or {})}
    return {"type": "function", "function": {"name": name, "description": description, "parameters": parameters}}


def describe_tools(agent: dict) -> list[dict]:
    """Only the tools allowed for this agent, the questions, and the only way to answer: plain text fields."""
    allowed_tools = [describe_tool(name, TOOLS[name][0]) for name in agent["tools"]]
    if agent["questions"]:
        questions = {question["name"]: describe_question(question) for question in agent["questions"]}
        allowed_tools.append(describe_tool("answer_questions", "Answers simple questions about the lead, after reading it. It returns the labels you can use.", questions))
    return [*allowed_tools, describe_tool("submit_answer", "Sends the final answer about the lead. Use it last.", {
        "explanation": {"type": "string", "description": "one short sentence, at most 25 words, with the facts that decide the answer"},
        "label": {"type": "string", "enum": [*agent["labels"], NEEDS_REVIEW]},
        "action": {"type": "string", "enum": list(ACTIONS), "description": "suggested next step"},
    })]
