"""Addresses, limits and the columns of the lead table."""
import os
from pathlib import Path

PROJECT_FOLDER = Path(__file__).resolve().parent.parent
PRESETS_FOLDER = PROJECT_FOLDER / "input_data" / "presets"
RESULTS_FOLDER = PROJECT_FOLDER / "output_data" / "evaluation"
DATABASE_FILE = Path(os.environ.get("DATABASE_FILE", PROJECT_FOLDER / "output_data" / "playground.db"))

# Any service that follows the OpenAI chat format works here: llama.cpp (the default), Ollama, OpenRouter.
MODEL_ADDRESS = os.environ.get("MODEL_ADDRESS", "http://localhost:8080/v1")
MODEL_NAME = os.environ.get("MODEL_NAME", "qwen3.5-2b")
MODEL_KEY = os.environ.get("MODEL_KEY", "")
WEBHOOK_KEY = os.environ.get("WEBHOOK_KEY", "")

MAXIMUM_STEPS = 10
MAXIMUM_REFUSED_ANSWERS = 2
MODEL_TIMEOUT_SECONDS = 300
MAXIMUM_TEXT_LENGTH = 600

PROFILE_COLUMNS = ("company", "what_it_does", "contact_role", "employees", "annual_revenue_usd", "country", "message")
TRIAL_COLUMNS = ("trial_tickets_answered", "trial_teammates_invited")
LEAD_COLUMNS = (*PROFILE_COLUMNS, *TRIAL_COLUMNS, "already_customer")
