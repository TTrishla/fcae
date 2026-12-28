# Step 04 (plan): client config, team workflow and deployment

Agreed 2026-12-18. A plan only: nothing here is built yet. FCAE stays on YAML config (no control tables).

## 1. The pattern

FCAE is a **metadata-driven pipeline**: the code is generic and the client YAML tells it what to do (sources,
columns, segments, target market, expansion). The metadata lives in files (YAML in Git); in Fabric it stays YAML.
Moving it to tables is only needed if non-coders or a portal must write it; even then a portal can open a pull
request so YAML stays the single source.

Three kinds of input, three homes:

| Input | Home | Examples |
| --- | --- | --- |
| The client's own files | Data contract, checked on arrival | Transaction exports, customer and product lists |
| Lookups (slow-changing, shared) | Seed files in `config/reference/` | Industry figures, customer type → industry code |
| Decisions (people choose) | `decisions.yaml` per client | Radius override, target market, expansion goal, approvals |

Every decision has a computed default where data can give one (the radius: 85% band edge). A person may only
override it, with a source and reason; gold carries the value used, its source and status into the reports.

## 2. Repo layout

```
config/
  pipeline.yaml                 shared settings (lead only)
  reference/                    shared lookups, industry figures (lead only)
  clients/
    <client_id>/
      client.yaml               sources, column mapping, segments, market, expansion
      decisions.yaml            radius override, target market, approvals
sql/
  gold/                         views every client gets
  clients/<client_id>/          client-specific views (only if needed)
pipelines/                      generic code, packaged as the core .whl
```

Today: one `config/clients/<client_id>.yaml` plus `<client_id>_operating_radius.csv`; moving to a folder per client
is a small change. Aim for no client-specific Python: one wheel for all clients.

Decisions in YAML (Git history gives who and when; these fields give the rest):

```yaml
operating_radius:               # only when the client insists on a radius other than the computed one
  - {location: Cleveland, radius_miles: 40, source: client, reason: "Owner wants 40",
     approved_by: "Owner name", approved_on: 2027-01-10}
target_market:
  status: approved              # suggested | approved
  approved_on: 2027-01-10
```

## 3. Who changes what (GitHub)

- `CODEOWNERS`: each client folder owned by its analyst; `config/pipeline.yaml`, `config/reference/`,
  `pipelines/`, `sql/gold/` owned by the lead.
- Branch protection on `main`: changes only by reviewed pull request.

## 4. Workflow

1. Analyst branches (`<client>/<change>`), edits only that client's YAML and/or SQL.
2. Tests in their **dev** workspace (Fabric "branch out" to a workspace) or locally.
3. Pull request → CI: YAML schema check (required fields, segments 2 to 5, valid `value_basis`), pipeline and tests
   for the changed client only (`only` filter in `pipelines/common/config.py`).
4. Owner reviews and merges.
5. CD (GitHub Actions):
   - config-only change: copy the client YAML to the client lakehouse Files (OneLake: `azcopy`, `az storage fs`, or
     the Fabric CLI `fab`), rerun the pipeline. Same wheel.
   - code change: build a new core .whl (semantic version), attach to each client workspace's Fabric Environment,
     deploy notebooks and pipelines with `fabric-cicd` (parameter file swaps dev/prod IDs).
   - rebuild views from `sql/` (hand-made views do not survive).

Client release snapshot: a Git tag per client, e.g. `demo_foodhub-v2`.

## 5. Environments

| | Local | Fabric dev | Fabric prod |
| --- | --- | --- | --- |
| Code + YAML | branch | `main` | release tag, manual approval |
| Runs | `make`, one client | Actions on merge | Actions with approval |
| Data | synthetic | synthetic / test | the client's, in its own restricted workspace and schema |

## 6. Guards (so the process does not rest on discipline)

| Guard | Stops |
| --- | --- |
| Prod workspace: analysts Viewer; only the CD service principal writes | Hand edits in prod |
| Branch protection + CODEOWNERS | Unreviewed changes |
| Views rebuilt from `sql/` on every deploy | Hand-made views living on quietly |
| Drift check: views in the lakehouse not in the repo, logged to `ops` | Forgotten "add it later" views |
| CI YAML schema check | Broken client configs |

Drafts in the analyst's dev lakehouse are fine; they count only once in the repo.

## 7. Never in YAML or Git

Secrets (GitHub secrets, Azure Key Vault), client data, customer names.

## 8. When to revisit

More than about 5 to 10 analysts editing at once, or clients approving without Git (portal writes a pull request).
