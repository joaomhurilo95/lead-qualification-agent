"""The page, its data, and the webhook that other systems call when a lead arrives."""
import hmac
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, StringConstraints, model_validator

from app import database
from app.agent import FIXED_INSTRUCTIONS
from app.rules import COMPARISONS, EFFECTS, IS_EMPTY, NUMBER_COMPARISONS
from app.settings import LEAD_COLUMNS, MODEL_NAME, WEBHOOK_KEY
from app.tools import ACTIONS, NEEDS_REVIEW, TOOLS
from app.worker import model_status, start_worker


@asynccontextmanager
async def start(_: FastAPI):
    database.start_database()
    start_worker()
    yield


application = FastAPI(title="Lead Qualification Agent", lifespan=start)

ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
OptionalText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] | None
RESERVED_NAMES = ("label_must_be", "because", "labels_you_can_use", "error")
Count = Annotated[int, Field(ge=0, le=1_000_000)]


class Lead(BaseModel):
    company: ShortText
    what_it_does: OptionalText = None
    contact_role: OptionalText = None
    employees: Annotated[int, Field(ge=1, le=10_000_000)] | None = None
    annual_revenue_usd: Annotated[int, Field(ge=0, le=10_000_000_000_000)] | None = None
    country: OptionalText = None
    message: OptionalText = None
    trial_tickets_answered: Count = 0
    trial_teammates_invited: Count = 0
    already_customer: bool = False


class Question(BaseModel):
    name: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{1,59}$")]
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=400)]


class Rule(BaseModel):
    column: ShortText        # a column of the lead, or the name of a question
    comparison: Literal[(*COMPARISONS, IS_EMPTY)]
    value: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] = ""
    effect: Literal[EFFECTS]
    label: ShortText

    @model_validator(mode="after")
    def check_value(self):
        if self.comparison != IS_EMPTY and not self.value:
            raise ValueError("a safety rule needs a value to compare with")
        if self.comparison in NUMBER_COMPARISONS:
            if self.column not in ("employees", "annual_revenue_usd", "trial_tickets_answered", "trial_teammates_invited"):
                raise ValueError(f"'{self.comparison}' only works with columns of numbers")
            float(self.value)
        return self


class Agent(BaseModel):
    name: ShortText
    prompt: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=6000)]
    labels: Annotated[list[ShortText], Field(min_length=2, max_length=8)]
    tools: Annotated[list[Literal[tuple(TOOLS)]], Field(min_length=1)]
    questions: Annotated[list[Question], Field(max_length=8)] = []
    rules: Annotated[list[Rule], Field(max_length=20)] = []
    runs_on_new_leads: bool = False

    @model_validator(mode="after")
    def check_questions(self):
        names = [question.name for question in self.questions]
        if len(set(names)) != len(names) or set(names) & {*LEAD_COLUMNS, *RESERVED_NAMES}:
            raise ValueError("each question needs its own name, different from the columns of the lead")
        if any(rule.column not in (*LEAD_COLUMNS, *names) for rule in self.rules):
            raise ValueError("a safety rule uses a column or a question that does not exist")
        return self

    @model_validator(mode="after")
    def check_labels(self):
        if len(set(self.labels)) != len(self.labels) or NEEDS_REVIEW in self.labels:
            raise ValueError(f"labels cannot repeat, and {NEEDS_REVIEW} already exists in every agent")
        if any(rule.label not in (*self.labels, NEEDS_REVIEW) for rule in self.rules):
            raise ValueError("a safety rule uses a label that this agent does not have")
        return self


class RunRequest(BaseModel):
    lead_ids: list[int] | None = None


class Review(BaseModel):
    label: ShortText


def require(found: bool) -> dict:
    if not found:
        raise HTTPException(404, "not found")
    return {"saved": True}


@application.get("/")
def show_page() -> FileResponse:
    return FileResponse(Path(__file__).parent / "page.html")


@application.get("/api/state")
def read_state() -> dict:
    return {
        "agents": database.read("SELECT * FROM agents ORDER BY agent_id"), "leads": database.read("SELECT * FROM leads ORDER BY lead_id"),
        "queue": database.read("SELECT * FROM queue"), "results": database.read_results(),
        "model_ready": model_status["ready"],
    }


@application.get("/api/options")
def read_options() -> dict:
    return {
        "model": MODEL_NAME, "tools": {name: description for name, (description, _) in TOOLS.items()}, "actions": ACTIONS,
        "comparisons": [*COMPARISONS, IS_EMPTY], "effects": EFFECTS, "columns": LEAD_COLUMNS, "fixed_instructions": FIXED_INSTRUCTIONS.strip("-\n"),
    }


@application.post("/api/agents")
def create_agent(agent: Agent) -> dict:
    return {"agent_id": database.insert("agents", database.AGENT_COLUMNS, agent.model_dump())}


@application.put("/api/agents/{agent_id}")
def change_agent(agent_id: int, agent: Agent) -> dict:
    return require(database.update("agents", "agent_id", agent_id, database.AGENT_COLUMNS, agent.model_dump()))


@application.delete("/api/agents/{agent_id}")
def delete_agent(agent_id: int) -> dict:
    return require(database.write("DELETE FROM agents WHERE agent_id = ?", (agent_id,)).rowcount == 1)


@application.post("/api/leads")
def create_lead(lead: Lead) -> dict:
    return {"lead_id": database.insert("leads", LEAD_COLUMNS, lead.model_dump())}


@application.put("/api/leads/{lead_id}")
def change_lead(lead_id: int, lead: Lead) -> dict:
    return require(database.update("leads", "lead_id", lead_id, LEAD_COLUMNS, lead.model_dump()))


@application.delete("/api/leads/{lead_id}")
def delete_lead(lead_id: int) -> dict:
    return require(database.write("DELETE FROM leads WHERE lead_id = ?", (lead_id,)).rowcount == 1)


@application.post("/api/agents/{agent_id}/run", status_code=202)
def run(agent_id: int, request: RunRequest) -> dict:
    require(bool(database.read("SELECT 1 FROM agents WHERE agent_id = ?", (agent_id,))))
    database.add_to_queue(agent_id, request.lead_ids)
    return {"queued": True}


@application.post("/api/stop")
def stop() -> dict:
    """Empties the queue. The lead the model is working on still finishes."""
    database.write("DELETE FROM queue WHERE status = 'waiting'")
    return {"stopped": True}


@application.post("/api/results/{agent_id}/{lead_id}/review")
def review_result(agent_id: int, lead_id: int, review: Review) -> dict:
    """The answer of a person, for the leads the agent did not decide."""
    agents = database.read("SELECT labels FROM agents WHERE agent_id = ?", (agent_id,))
    if not agents or review.label not in agents[0]["labels"]:
        raise HTTPException(422, "this agent does not have this label")
    query = "UPDATE results SET label = ?, decided_by = 'person' WHERE agent_id = ? AND lead_id = ? AND label = ?"
    return require(database.write(query, (review.label, agent_id, lead_id, NEEDS_REVIEW)).rowcount == 1)


@application.post("/api/results/{agent_id}/{lead_id}/approve")
def approve_action(agent_id: int, lead_id: int) -> dict:
    """In this demo the approval is only registered: nothing is sent."""
    query = "UPDATE results SET action_approved = 1 WHERE agent_id = ? AND lead_id = ?"
    return require(database.write(query, (agent_id, lead_id)).rowcount == 1)


@application.post("/api/reset")
def reset() -> dict:
    database.load_presets()
    return {"saved": True}


@application.post("/webhook/leads", status_code=202)
def receive_lead(lead: Lead, x_webhook_key: Annotated[str, Header()] = "") -> dict:
    """For other systems. It stores the lead and answers at once; the database puts the agents to work."""
    if not WEBHOOK_KEY or not hmac.compare_digest(x_webhook_key.encode(), WEBHOOK_KEY.encode()):
        raise HTTPException(401, "invalid webhook key")
    return create_lead(lead)
