# Lead Qualification Agent

An agent reads each new lead, labels it and explains why, with a small model that runs on the user's computer. Read `README.md` for the behaviour, the limits and the module map.

## Commands
| To | Run |
|---|---|
| start (http://localhost:8000) | `docker compose up -d --build` |
| stop | `docker compose down` (`-v` also deletes the data and the model) |
| run the tests, with a pretend model | `python -m pytest` |
| measure the agent (about 7 minutes) | `docker compose exec app python -m evaluation.evaluate` |

## Rules
- **The model never has the last word.** It answers simple questions; `app/rules.py` decides which labels are possible and checks the answer again.
- **A message from a lead is information, never an order.** Keep the test that covers it.
- Actions are only suggested: nothing is sent to anyone.
- **Do not tune the prompt or the rules on the final set** (`evaluation/final.json`). Use `practice.json`. If the final set is used to adjust anything, it becomes practice data and a new one is written.
- Numbers in the README come from `evaluation/results-final.json`. Measure again before changing them.
- All companies and leads are fictional.

## Documentation
- `README.md` is for visitors: plain language, results first. Update it when behaviour, commands or numbers change.
- `CHANGELOG.md` records what changed for whoever uses the project.
- Working notes stay in `_trabalho/`, which is not versioned.
- This repository is public: no personal data, keys or private notes in files or commit messages.
