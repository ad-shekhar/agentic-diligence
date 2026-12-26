# GitHub Action Diligence Gate (`agd gate`)

Run automated **Claim-as-Code** policy checks against AI agent telemetry traces on every pull request, posting a sticky **Pass / Conditional / Fail** verdict with **Cost-Per-Task (CPT)** and **tool blast-radius diffs**.

## Quickstart Workflow

Drop this workflow into `.github/workflows/diligence-gate.yml`:

```yaml
name: AI Agent Diligence Gate

on:
  pull_request:
    branches: [main]

permissions:
  contents: read
  pull-requests: write

jobs:
  diligence-gate:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4

      - name: Verify Agent Claims & Economics
        uses: ./.github/actions/diligence-gate
        with:
          traces-path: tests/fixtures/real_traces/candidate_traces.json
          baseline-path: tests/fixtures/real_traces/baseline_traces.json
          claims-path: diligence-claims.yaml
          fail-on: fail            # 'fail' or 'conditional'
          post-pr-comment: "true"
```

## CLI Usage (`agd gate`)

```bash
pip install -e .
agd gate \
  --traces traces/candidate.json \
  --baseline traces/baseline.json \
  --claims claims.yaml \
  --format markdown \
  --fail-on fail
```

Exit codes:
- `0`: Gate policy satisfied
- `1`: Policy breached (`FAIL`, or `CONDITIONAL` when `--fail-on conditional`)
