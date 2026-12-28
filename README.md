# FCAE: Foundation, Customer Atlas, Expansion

FCAE turns a small business's customer transactions into a ranked growth plan with dollar figures. Data engineering
computes every number; a team of AI agents, the Growth Analyst, reads those numbers and explains what to do next.

**Demo:** https://ttrishla.github.io/fcae/ (reports only; the agents run on your own computer, see below).
The demo business and its transactions are synthetic. Market figures are public data (US Census, BLS).

## How it works

```
transactions (CSV) + public market data
   -> bronze -> silver -> gold     Python + DuckDB: cleaning, checks, every metric
        |-> reports                Cube, Superset and the website
        `-> Growth Analyst         LangGraph + Gemini: chooses the figures, ranks the actions
```

| Part | What it answers |
| --- | --- |
| Data Foundation | Is the data clean and complete? |
| Customer Atlas and Industry Analysis | Who are the customers, where are they, how much of the market is reached? |
| Expansion Blueprint | Where to grow, and what each area is worth over five years |
| Growth Analyst | "Where should I grow next, and what is it worth?" in plain words |

## Growth Analyst

Ask a question and four agents work on it, coordinated with LangGraph:

```
question -> Local Growth analyst -+
         -> Expansion analyst    -+-> Strategist -> Reviewer -> ranked plan
                                          ^------------+  sent back once if it does not hold up
```

The two analysts work at the same time, each on its own tables. The Strategist ranks the actions. The Reviewer looks
for true numbers used in the wrong way; concerns it still has at the end are shown to the owner.

Language models are good at weighing options and unreliable at arithmetic, so the agents are kept away from arithmetic:

- **They can only look up.** Each has two tools: read rows of an approved table, and submit its work. No SQL, no sums, read-only.
- **Figures come from the data.** An agent points to a cell and the code fills in the value.
- **Wording is checked.** Work containing a number that is not in the data they read is sent back to be fixed.
- **Their work is shown.** Every answer lists the lookups behind it. Customer names are never sent to the model.

The check proves that a number exists in the data, not that the sentence around it is right. That is the Reviewer's
job, and it can miss things, so figures are shown next to their source.

Code: `ai/growth_analyst/`. Settings and approved tables: `config/ai.yaml`.
Design: `docs/build/step-05-growth-analyst.md`.

## Run it

Needs Python 3.12 (or [uv](https://docs.astral.sh/uv/)). The first run downloads the public market data.

```
make setup            # install
make foodhub          # synthetic data -> bronze -> silver -> gold
cp -n .env.example .env   # then put your Gemini API key in .env (free key: https://aistudio.google.com/apikey)
make ask Q="Where should I grow next, and what is it worth?"
make test
```

Use a key from a Google project without billing to stay on the free tier. On that tier Google may use what you send to
improve its products, so never use it with real client data. The full website, with the agents at http://localhost:3000/analyst,
is described in `website/README.md`.

## Credits

Third-party software, data sources, AI tools and the build timeline are in [CREDITS.md](CREDITS.md).
