"""Takes one task at a time from the queue and runs the agent."""
import logging
import threading
import time

import requests

from app.agent import model_is_ready, run_agent
from app.database import finish_task, take_next_task
from app.settings import MODEL_NAME
from app.tools import NEEDS_REVIEW

logger = logging.getLogger("uvicorn.error")
SECONDS_BETWEEN_CHECKS = 1
SECONDS_BETWEEN_MODEL_CHECKS = 3
model_status = {"ready": False}


def run_task(agent: dict, lead: dict) -> dict:
    try:
        return run_agent(agent, lead)
    except (requests.RequestException, KeyError, IndexError, ValueError) as error:
        logger.warning("the model did not answer: %s", type(error).__name__)
        model_status["ready"] = model_is_ready()
        return {
            "label": NEEDS_REVIEW, "explanation": "The model did not answer.", "action": "no_action", "decided_by": "agent",
            "review_reason": "The model stopped answering. Classify again in a moment.",
            "model_name": MODEL_NAME, "tokens": 0, "duration_seconds": 0, "steps": [],
        }


def work_forever() -> None:
    while True:
        if not model_status["ready"]:        # the queue waits: on the first run the model is still downloading
            model_status["ready"] = model_is_ready()
            if not model_status["ready"]:
                time.sleep(SECONDS_BETWEEN_MODEL_CHECKS)
                continue
        try:
            task = take_next_task()
            if task:
                result = run_task(**task)
                finish_task(task["agent"], task["lead"], result)
                logger.info("%s, %s: %s in %ss", task["agent"]["name"], task["lead"]["company"], result["label"], result["duration_seconds"])
                continue
        except Exception:      # one bad task must not stop the others
            logger.exception("the task failed")
        time.sleep(SECONDS_BETWEEN_CHECKS)


def start_worker() -> None:
    threading.Thread(target=work_forever, daemon=True).start()
