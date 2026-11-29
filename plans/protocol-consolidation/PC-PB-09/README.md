# PC-PB-09 — Canonical graph compilation

## Step 1: Variant configuration ownership

Baseline: 073b0e1 (PB-08 ledger). The selected concrete stage specification
owns its configuration values. VariantSpec v3 keeps factor selections and
one canonical digest per computation stage, committing to both kind and
validated config. The binding is independent of run-specific paths and IDs.
Five duplicate variant-stage config models and their construction branches
are removed. The digest uses the same validated base configuration as the
frozen stage, including defaults when an authored subclass customizes
serialization. No reader or compatibility alias for the replaced v2 variant
format is added. Historical v2 variant records belong to their producing
protocol; no historical record was rewritten.

Evidence:
- Authoring, protocol, config contract, run-plan relationships and inspection:
  165 passed, 9 subtests (before final custom-serializer normalization).
- Final protocol and focused variant relationship/stability checks:
  76 passed, 11 subtests (overlaps the first selection).
- Actual documented variants.py workflow: 1 passed in 232.01s. Four runs
  across two variants and two replicates, with prepare and train stages;
  expected distinct model results preserved. The workflow began before the
  custom-serializer normalization correction. All four completed plan
  records were rechecked against the final digest implementation and matched.
- Pyrefly, Ruff and formatting checks passed.

Runtime reduction for this increment: 69 lines. Local audit of all four
real runs: .viper/audits/pb09-variant-config/variant-workflow.json.

This is not the complete canonical graph. Next remove duplicate embedded
stage specifications in completion records by binding each completion to its
exact frozen application, and consolidate realized same-run/prior-run result
relationships. Preserve all existing scientific validation and execution
evidence. Final graph compilation, representative benchmark/fan-out parity
and independent review remain outstanding.
