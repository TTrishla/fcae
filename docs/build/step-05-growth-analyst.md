# Step 5: Growth Analyst, a team of agents

**Goal:** the owner asks a growth question in plain words and gets a ranked action plan, every figure traceable to
gold. Built 2026-12-27, ahead of the reports pass, for a hackathon entry.

## The team

| Agent | Job | Hands over |
| --- | --- | --- |
| Local Growth analyst | Zip codes, products, cross-selling, ideal customers, seasonality | Findings with figures |
| Expansion analyst | New cities, the goal, partners, competitors, market share | Findings with figures |
| Strategist | One ranked plan from both sets of findings | The plan |
| Reviewer | Is each number used correctly, does the ranking hold, is a risk missing? | Concerns, or approval |

The analysts run at the same time. The Reviewer can send the plan back `max_revisions` times (1); concerns left after
that are shown to the owner. If one analyst fails, the answer says so; if both fail, there is no answer.

## Design

| Piece | File | Job |
| --- | --- | --- |
| Lookups | `ai/growth_analyst/data.py` | Read-only rows from the tables listed in `config/ai.yaml`: columns, filters, sort, limit |
| Check | `ai/growth_analyst/plan.py` | Fills figures in from their cells; rejects numbers that are not in the lookups (findings, plan and review) |
| Agents | `ai/growth_analyst/agent.py` | Instructions, tools (`look_up` and one submit tool each) and the LangGraph graph |
| Command line | `ai/growth_analyst/__main__.py` | `make ask Q="..."` |
| Web page | `/analyst`, `POST /api/analyst` in `website/server.py` | Local site: one question at a time. Hosted version: `website/hosted.py`, see step 6 |

## Decisions

- **No SQL tool.** The agent cannot aggregate, so "AI never computes a metric" is enforced by the code.
- **LangGraph between the agents, LangChain to reach the model.** LangGraph runs the analysts in parallel, passes work on
  and loops back after a review. LangChain connects to Google Gemini, so another provider is a small change. Later
  agents of the AI plan become new nodes.
- **Gemini free tier (2026-12-28).** Chosen by the owner because it costs nothing. Google may use what is sent to improve
  its products and people may read it: synthetic data only, never a real client. Its terms do not allow the free tier
  for users in the European Economic Area, Switzerland or the UK. The agents share one pace (`requests_per_minute`).
- **Reads gold directly.** Moving measures to Cube through the MCP server stays the plan for later.
- **`customer_name` and `client_name` are hidden** from the model.
- **Off the public site.** GitHub Pages cannot hold an API key. Hosting it needs a small server, a key kept as a
  secret, a rate limit per visitor and a spending limit.

## Limits

- The number check cannot tell whether a real number is used in the wrong sentence. The Reviewer looks for that, but it
  is a model too.
- Four or more agent runs per question: slower and dearer than one agent. Tokens per agent are in the answer's `log`.
- Tests replace the Gemini API with scripted replies: they prove the lookups, the check and the loop, not the
  quality of the advice. That needs real runs and a small set of questions with known answers.
