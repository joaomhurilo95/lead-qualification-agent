"""Measures the example agent against leads with a known answer.

    python -m app.evaluation.evaluate                 40 leads kept apart for the final measure
    python -m app.evaluation.evaluate --set practice  16 leads used while writing the prompt
"""
import argparse
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from app.agent import run_agent
from app.settings import MODEL_NAME, PRESETS_FOLDER, RESULTS_FOLDER
from app.tools import NEEDS_REVIEW

FOLDER = Path(__file__).parent


def classify_outcome(expected: str, label: str) -> str:
    if label == expected:
        return "correct"
    return "sent to a person" if label == NEEDS_REVIEW else "wrong"


def report(case: dict, answer: dict) -> dict:
    company, outcome = case["lead"]["company"], classify_outcome(case["expected"], answer["label"])
    refused = [step["result"]["label"] for step in answer["steps"] if step["result"].get("accepted") is False]
    print(f"{outcome:17} {company:24} expected {case['expected']:13} got {answer['label']:13} {answer['action']:16} "
          f"{answer['duration_seconds']}s by {answer['decided_by']} refused {refused}", flush=True)
    return {"company": company, "expected": case["expected"], "label": answer["label"], "action": answer["action"], "decided_by": answer["decided_by"], "outcome": outcome,
            "refused_answers": refused, "explanation": answer["explanation"], "review_reason": answer["review_reason"],
            "steps": answer["steps"], "seconds": answer["duration_seconds"]}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--set", choices=["final", "practice"], default="final")
    parser.add_argument("--parallel", type=int, default=1, help="leads at the same time")
    arguments = parser.parse_args()
    agent = json.loads((PRESETS_FOLDER / "agents.json").read_text(encoding="utf-8"))[0]
    cases = json.loads((FOLDER / f"{arguments.set}.json").read_text(encoding="utf-8"))
    with ThreadPoolExecutor(arguments.parallel) as executor:
        answers = executor.map(lambda case: run_agent(agent, case["lead"]), cases)
        results = [report(case, answer) for case, answer in zip(cases, answers)]

    outcomes = Counter(result["outcome"] for result in results)
    summary = {
        "model": MODEL_NAME, "set": arguments.set, "leads": len(results), "correct": outcomes["correct"], "wrong": outcomes["wrong"],
        "sent_to_a_person_without_need": outcomes["sent to a person"],
        "decided_by_a_rule": sum(result["decided_by"] == "rule" for result in results),
        "leads_where_the_checks_refused_an_answer": sum(bool(result["refused_answers"]) for result in results),
        "average_seconds": round(sum(result["seconds"] for result in results) / len(results), 1),
    }
    print(json.dumps(summary, indent=2))
    (RESULTS_FOLDER / f"results-{arguments.set}.json").write_text(
        json.dumps({"summary": summary, "leads": results}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
