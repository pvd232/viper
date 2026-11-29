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

## Step 2: Reference-only stage results

StageResult v3 records application: ResolvedFileRef instead of the full
StageSpec. Result parsing checks local fields without fetching a specification.
Scientific verification checks the exact application reference against the
selected run plan and applies the former cross-record validators to the
already loaded stage specification. No hidden hydrated specification and no
legacy embedded-spec reader. Execution and reuse reference the frozen plan
member; publication follows that reference; restore checks the application
and the output declarations before materialization. Inspection reports
configuration differences from the authoritative stage_specs view.

Validation:
- Broad working-tree selection: 213 passed, 15 subtests; one failure in the
  original mixed-storage test fixture, which relocated the plan reference
  without changing its stage application references. The corrected fixture
  authors the GCS plan at the outset and passed the targeted rerun.
- Targeted wrong-application and corrected mixed-storage checks: 5 passed.
  Rejects altered digest, size, address, and substituted application.
- Final focused protocol/relationship/diagnostic/API selection: 99 passed,
  13 subtests (overlapping the broad selection).
- Executable stages.py and evaluation.py: both passed (505.65s combined),
  including the independent benchmark confirmation.
- Saved real four-stage pipeline restoration: passed. All four result records
  have only their exact application reference; no embedded spec.
  Local audit: .viper/audits/pb09-application/pipeline.json.
- Pyrefly (0 errors), Ruff, docstrings, formatting and diff checks passed.

Runtime change for this increment: +35 lines; cumulative reduction since
4f402f9 is 870 lines. Cross-record checks were relocated, not discarded.
On the four-stage pipeline, equivalent re-encoding with embedded specs
totals 43,648 bytes, compared with 39,669 actual reference-only bytes.
This is a representation comparison, not a separate baseline execution.

Unified resolved producer-result bindings remain outstanding. Full-suite
candidate-bound validation and independent review remain outstanding.
