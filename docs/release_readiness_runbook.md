# Release Readiness Runbook

## Goal
Decide deployment `go/no-go` from measurable quality, reliability, and security evidence.

## API Check
Call `POST /api/v1/retrieval/release/readiness` as admin.

Example payload:

```json
{
  "tenant_id": "TENANT_ID",
  "window_minutes": 1440,
  "evaluation_limit": 300
}
```

## CLI Check
Run:

```bash
python -m app.scripts.run_release_readiness --tenant-id TENANT_ID --window-minutes 1440 --evaluation-limit 300
```

## Gate Policy
- `status=ready` and `release_ready=true` means go.
- Any `blockers` means no-go until corrected.
- Treat `tenant_integrity_violation` and `critical_reliability_status` as immediate stop conditions.

## Operational Actions
- If `evaluation_gate_failed`: improve retrieval grounding, citation coverage, prompt controls.
- If `p95_latency_above_threshold`: reduce fanout, increase retrieval capacity, tune index strategy.
- If `backpressure_deferrals_above_slo`: increase worker capacity, rebalance tenant load, tune ingest limits.
- If `security_headers_disabled`: enable `ENTERPRISE_SECURITY_HEADERS_ENABLED` before release.
