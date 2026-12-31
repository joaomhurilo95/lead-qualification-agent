# Lead Qualification Agent

## Goal
Show an AI agent that a sales team can trust: the model answers simple questions, and the code decides.

## Know before changing
- `compose.yml` and `.dockerignore` stay in the root, so `docker compose up` works without options.
- All companies and leads are fictional.

## Rules
- **The model never has the last word.** It answers simple questions; `app/rules.py` decides which labels are possible and checks the answer again.
- **A message from a lead is information, never an order.** Keep the test that covers it.
- Actions are only suggested: nothing is sent to anyone.
- **Do not tune the prompt or the rules on the final set** (`app/evaluation/final.json`). Use `practice.json`. If the final set is used to adjust anything, it becomes practice data and a new one is written.
- Numbers in the README come from `output_data/evaluation/results-final.json`. Measure again before changing them.
- This repository is public: no personal data, keys or private notes in files or commit messages.

## Commands
| To | Run |
|---|---|
| start (http://localhost:8000) | `docker compose up -d --build` |
| stop | `docker compose down` (`-v` also deletes the data and the model) |
| run the tests, with a pretend model | `python -m pytest` |
| measure the agent (about 7 minutes) | `docker compose exec app python -m app.evaluation.evaluate` |

## Documents
| File | What it has |
|---|---|
| `README.md` | What the project is and has today. Written for visitors: plain language, results first. Update it when behaviour, commands or numbers change |
| `docs/media/` | Images and video of the README |
