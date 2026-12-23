"""Every query of the project. SQLite keeps everything in one file."""
import json
import sqlite3
from contextlib import closing

from app.settings import DATABASE_FILE, LEAD_COLUMNS, PRESETS_FOLDER

SCHEMA = """
CREATE TABLE IF NOT EXISTS agents (
    agent_id INTEGER PRIMARY KEY, name TEXT NOT NULL, prompt TEXT NOT NULL,
    labels TEXT NOT NULL, tools TEXT NOT NULL, questions TEXT NOT NULL, rules TEXT NOT NULL,
    runs_on_new_leads INTEGER NOT NULL DEFAULT 0, version INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS leads (
    lead_id INTEGER PRIMARY KEY, company TEXT NOT NULL, what_it_does TEXT, contact_role TEXT,
    employees INTEGER CHECK (employees > 0), annual_revenue_usd INTEGER CHECK (annual_revenue_usd >= 0), country TEXT, message TEXT,
    trial_tickets_answered INTEGER NOT NULL DEFAULT 0 CHECK (trial_tickets_answered >= 0),
    trial_teammates_invited INTEGER NOT NULL DEFAULT 0 CHECK (trial_teammates_invited >= 0),
    already_customer INTEGER NOT NULL DEFAULT 0 CHECK (already_customer IN (0, 1)), version INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS queue (
    agent_id INTEGER REFERENCES agents ON DELETE CASCADE, lead_id INTEGER REFERENCES leads ON DELETE CASCADE,
    status TEXT NOT NULL DEFAULT 'waiting', PRIMARY KEY (agent_id, lead_id)
);
-- The versions tell when the prompt or the data changed after the answer.
CREATE TABLE IF NOT EXISTS results (
    agent_id INTEGER REFERENCES agents ON DELETE CASCADE, lead_id INTEGER REFERENCES leads ON DELETE CASCADE,
    label TEXT NOT NULL, explanation TEXT NOT NULL, action TEXT NOT NULL, review_reason TEXT, decided_by TEXT NOT NULL,
    action_approved INTEGER NOT NULL DEFAULT 0, model_name TEXT NOT NULL, tokens INTEGER NOT NULL, duration_seconds REAL NOT NULL,
    steps TEXT NOT NULL, agent_version INTEGER NOT NULL, lead_version INTEGER NOT NULL, PRIMARY KEY (agent_id, lead_id)
);
-- What wakes an agent up: any new row in leads, no matter which system wrote it.
CREATE TRIGGER IF NOT EXISTS wake_agents AFTER INSERT ON leads BEGIN
    INSERT INTO queue (agent_id, lead_id) SELECT agent_id, NEW.lead_id FROM agents WHERE runs_on_new_leads = 1;
END;
"""
JSON_COLUMNS = ("labels", "tools", "questions", "rules", "steps")
AGENT_COLUMNS = ("name", "prompt", "labels", "tools", "questions", "rules", "runs_on_new_leads")
RESULT_COLUMNS = ("label", "explanation", "action", "review_reason", "decided_by", "model_name", "tokens", "duration_seconds", "steps")


def connect() -> sqlite3.Connection:
    connection = sqlite3.connect(DATABASE_FILE, timeout=20)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def read(query: str, values: tuple = ()) -> list[dict]:
    with closing(connect()) as connection:
        rows = [dict(row) for row in connection.execute(query, values)]
    return [{name: json.loads(value) if name in JSON_COLUMNS else value for name, value in row.items()} for row in rows]


def write(query: str, values: tuple = ()) -> sqlite3.Cursor:
    with closing(connect()) as connection, connection:
        return connection.execute(query, values)


def prepare_values(columns: tuple, record: dict) -> tuple:
    return tuple(json.dumps(record[name], ensure_ascii=False) if name in JSON_COLUMNS else record.get(name) for name in columns)


def insert(table: str, columns: tuple, record: dict) -> int:
    marks = ", ".join("?" * len(columns))
    return write(f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({marks})", prepare_values(columns, record)).lastrowid


def update(table: str, key: str, record_id: int, columns: tuple, record: dict) -> bool:
    assignments = ", ".join(f"{name} = ?" for name in columns)
    query = f"UPDATE {table} SET {assignments}, version = version + 1 WHERE {key} = ?"
    return write(query, (*prepare_values(columns, record), record_id)).rowcount == 1


def start_database() -> None:
    DATABASE_FILE.parent.mkdir(parents=True, exist_ok=True)
    with closing(connect()) as connection:
        connection.executescript(SCHEMA)
    write("UPDATE queue SET status = 'waiting'")      # work interrupted by a restart starts again
    if not read("SELECT 1 FROM agents LIMIT 1") and not read("SELECT 1 FROM leads LIMIT 1"):
        load_presets()


def load_presets() -> None:
    """Back to the example agents and leads. The leads come first, so that they do not wake any agent."""
    for table in ("queue", "results", "agents", "leads"):
        write(f"DELETE FROM {table}")
    for lead in json.loads((PRESETS_FOLDER / "leads.json").read_text(encoding="utf-8")):
        insert("leads", LEAD_COLUMNS, lead)
    for agent in json.loads((PRESETS_FOLDER / "agents.json").read_text(encoding="utf-8")):
        insert("agents", AGENT_COLUMNS, agent)


def add_to_queue(agent_id: int, lead_ids: list[int] | None) -> None:
    for lead in read("SELECT lead_id FROM leads ORDER BY lead_id"):
        if lead_ids is None or lead["lead_id"] in lead_ids:
            write("INSERT OR IGNORE INTO queue (agent_id, lead_id) VALUES (?, ?)", (agent_id, lead["lead_id"]))


def take_next_task() -> dict | None:
    tasks = read("SELECT agent_id, lead_id FROM queue WHERE status = 'waiting' ORDER BY rowid LIMIT 1")
    if not tasks:
        return None
    task = tasks[0]
    write("UPDATE queue SET status = 'working' WHERE agent_id = ? AND lead_id = ?", (task["agent_id"], task["lead_id"]))
    agents = read("SELECT * FROM agents WHERE agent_id = ?", (task["agent_id"],))
    leads = read("SELECT * FROM leads WHERE lead_id = ?", (task["lead_id"],))
    return {"agent": agents[0], "lead": leads[0]} if agents and leads else None


def finish_task(agent: dict, lead: dict, result: dict) -> None:
    key = (agent["agent_id"], lead["lead_id"])
    with closing(connect()) as connection, connection:
        connection.execute("DELETE FROM queue WHERE agent_id = ? AND lead_id = ?", key)
        # The agent or the lead may have been deleted while the model was working.
        still_exists = connection.execute("SELECT 1 FROM agents, leads WHERE agent_id = ? AND lead_id = ?", key).fetchone()
        if still_exists:
            columns = ("agent_id", "lead_id", *RESULT_COLUMNS, "agent_version", "lead_version")
            values = (*key, *prepare_values(RESULT_COLUMNS, result), agent["version"], lead["version"])
            connection.execute(f"INSERT OR REPLACE INTO results ({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})", values)


def read_results() -> list[dict]:
    return read("""
        SELECT results.*, agent_version <> agents.version OR lead_version <> leads.version AS outdated
        FROM results JOIN agents USING (agent_id) JOIN leads USING (lead_id)
    """)
