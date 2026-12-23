"""The page's data and the webhook, on a temporary database. The worker is off, so tasks stay in the queue."""
import json

import pytest
from fastapi.testclient import TestClient

from app import database, server
from app.agent import run_agent

LEAD = {"company": "Candle Shop", "employees": 24, "country": "Canada"}


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(database, "DATABASE_FILE", tmp_path / "test.db")
    monkeypatch.setattr(server, "WEBHOOK_KEY", "secret")
    monkeypatch.setattr(server, "start_worker", lambda: None)
    with TestClient(server.application) as test_client:
        yield test_client


def state(client):
    return client.get("/api/state").json()


def answer_everything(label):
    def model(messages, tools):
        read = [message for message in messages if message["role"] == "tool"]
        name = tools[len(read)]["function"]["name"]
        facts = {question["name"]: "yes" for question in task["agent"]["questions"]} | {"used_the_trial_seriously": "no", "student_or_seller": "no"}
        arguments = json.dumps({"submit_answer": {"label": label, "action": "no_action", "explanation": "ok"}, "answer_questions": facts}.get(name, {}))
        return {"choices": [{"message": {"tool_calls": [{"id": "1", "function": {"name": name, "arguments": arguments}}]}}]}
    task = database.take_next_task()
    database.finish_task(task["agent"], task["lead"], run_agent(task["agent"], task["lead"], ask=model))


def test_first_run_loads_the_examples_without_waking_agents(client):
    assert (len(state(client)["agents"]), len(state(client)["leads"]), state(client)["queue"]) == (2, 8, [])


def test_webhook_stores_the_lead_and_wakes_only_the_automatic_agent(client):
    response = client.post("/webhook/leads", json=LEAD, headers={"X-Webhook-Key": "secret"})
    assert response.status_code == 202
    assert [(task["agent_id"], task["lead_id"]) for task in state(client)["queue"]] == [(1, response.json()["lead_id"])]


@pytest.mark.parametrize("headers", [{}, {"X-Webhook-Key": "wrong"}])
def test_webhook_refuses_other_keys(client, headers):
    assert client.post("/webhook/leads", json=LEAD, headers=headers).status_code == 401
    assert len(state(client)["leads"]) == 8


@pytest.mark.parametrize("change", [{"annual_revenue_usd": -1}, {"employees": 0}, {"employees": 2.5}, {"trial_tickets_answered": -3}, {"company": "  "}, {"message": "x" * 3000}])
def test_impossible_values_are_refused(client, change):
    assert client.put("/api/leads/1", json=LEAD | change).status_code == 422


def test_one_billion_is_accepted_and_marks_the_answer_as_outdated(client):
    client.post("/api/agents/1/run", json={"lead_ids": [1]})
    answer_everything("MQL")
    assert (state(client)["results"][0]["label"], state(client)["results"][0]["outdated"]) == ("MQL", 0)
    lead = {name: value for name, value in state(client)["leads"][0].items() if name not in ("lead_id", "version")}
    assert client.put("/api/leads/1", json=lead | {"annual_revenue_usd": 1_000_000_000}).status_code == 200
    assert state(client)["results"][0]["outdated"] == 1


def test_person_decides_only_what_needs_review(client):
    client.post("/api/agents/1/run", json={"lead_ids": [1]})
    answer_everything("NEEDS REVIEW")
    assert client.post("/api/results/1/1/review", json={"label": "INVENTED"}).status_code == 422
    assert client.post("/api/results/1/1/review", json={"label": "MQL"}).status_code == 200
    assert (state(client)["results"][0]["label"], state(client)["results"][0]["decided_by"]) == ("MQL", "person")
    assert client.post("/api/results/1/1/review", json={"label": "PQL"}).status_code == 404


def test_agents_can_be_created_changed_and_deleted(client):
    agent = {"name": "Size", "prompt": "Large or small?", "labels": ["LARGE", "SMALL"], "tools": ["read_lead"], "rules": []}
    agent_id = client.post("/api/agents", json=agent).json()["agent_id"]
    assert client.put(f"/api/agents/{agent_id}", json=agent | {"name": "Size 2"}).status_code == 200
    assert client.delete(f"/api/agents/{agent_id}").status_code == 200
    assert client.delete(f"/api/agents/{agent_id}").status_code == 404
    rule = {"column": "country", "comparison": "is less than", "value": "5", "effect": "must be", "label": "LARGE"}
    question = {"name": "has_stores", "question": "Does it have stores?"}
    rule_with_question = {"column": "has_stores", "comparison": "is one of", "value": "yes", "effect": "must be", "label": "LARGE"}
    assert client.post("/api/agents", json=agent | {"questions": [question], "rules": [rule_with_question]}).status_code == 200
    for change in ({"rules": [rule_with_question]}, {"questions": [question, question]}, {"questions": [question | {"name": "country"}]}, {"questions": [question | {"name": "because"}]}, {"questions": [question | {"name": "Has stores"}]},
                   {"labels": ["ONE"]}, {"tools": []}, {"tools": ["send_money"]}, {"prompt": " "}, {"labels": ["A", "NEEDS REVIEW"]}, {"rules": [rule]},
                   {"rules": [rule | {"column": "employees", "value": "many"}]}, {"rules": [rule | {"column": "employees", "value": " "}]}, {"rules": [rule | {"column": "employees", "label": "OTHER"}]}):
        assert client.post("/api/agents", json=agent | change).status_code == 422, change


def test_deleting_a_lead_during_the_work_is_safe(client):
    client.post("/api/agents/1/run", json={"lead_ids": [1]})
    task = database.take_next_task()
    client.delete("/api/leads/1")
    result = {"label": "MQL", "explanation": "", "action": "no_action", "review_reason": None, "decided_by": "agent", "model_name": "", "tokens": 0, "duration_seconds": 0, "steps": []}
    database.finish_task(task["agent"], task["lead"], result)
    assert state(client)["results"] == []


def test_stop_and_reset(client):
    client.post("/api/agents/1/run", json={})
    assert len(state(client)["queue"]) == 8
    client.post("/api/stop")
    assert state(client)["queue"] == []
    client.delete("/api/leads/1")
    client.post("/api/reset")
    assert len(state(client)["leads"]) == 8


def test_queue_waits_while_the_model_is_not_ready(monkeypatch):
    from app import worker

    class Enough(Exception):
        pass

    def stop_the_loop(_):
        raise Enough

    monkeypatch.setitem(worker.model_status, "ready", False)
    monkeypatch.setattr(worker, "model_is_ready", lambda: False)
    monkeypatch.setattr(worker.time, "sleep", stop_the_loop)
    monkeypatch.setattr(worker, "take_next_task", lambda: pytest.fail("a task was taken before the model was ready"))
    with pytest.raises(Enough):
        worker.work_forever()
