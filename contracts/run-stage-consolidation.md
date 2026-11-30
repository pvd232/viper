# Run and stage consolidation

Baseline: `03429ef9dccdde172caf2221a67c462ec3de6b0f`.

## Claim

A saved stage executes through the ordinary run coordinator as a complete
single-stage run. A selected stage never writes a partial result for its parent.

## Requirement and verification

| ID | Requirement | Implementation owner | Observing check |
| --- | --- | --- | --- |
| RSC-REQ-01 | Resolve a saved plan from its path and retain its frozen identity during execution and retry. | [Workspace](../src/viper/workspace.py), [repository](../src/viper/repository.py) | [Independent runs and retry](../tests/test_run_execution.py) |
| RSC-REQ-02 | Reuse the existing run if it contains only the selected stage; otherwise freeze a separate complete plan preserving source, environment, configuration, seed, execution policy and selected metrics. Require explicit immutable bindings for former same-run dependencies. | [Authoring](../src/viper/authoring.py), [execution](../src/viper/execution/__init__.py) | [Independent runs and retry](../tests/test_run_execution.py) |
| RSC-REQ-03 | Expose the same typed, verified run result through Python, CLI and execute-mode MCP. Confine MCP calls to the server workspace. | [Typed API](../src/viper/api.py), [CLI](../src/viper/cli.py), [MCP](../src/viper/mcp.py) | [Stage API parity](../tests/test_api.py) |
| RSC-REQ-04 | Permit a diagnostic report as an ordinary terminal result, but never as an input to another stage. Keep benchmark model selection and confirmation requirements. | [Plan verification](../src/viper/_verification/plan.py), [artifact binding](../src/viper/verification.py) | [Diagnostic authoring](../tests/test_diagnostic_stage.py), [plan verification](../tests/test_verification.py) |

## Protocol dispositions

- No persisted record type or serialized field is renamed. The existing
  `estimator` field selects the terminal artifact of an ordinary run and the
  training model of a benchmarked run.
- This supersedes the diagnostic-result restriction in AUG-REQ-01, but not the
  diagnostic downstream-input restriction. Historical acceptance records
  describe their original revision.
- An independent evaluation may retain a benchmark input's role without
  claiming benchmark confirmation. It does not inherit the parent's
  benchmark ID.
- An ordinary terminal run and its attempts remain the only execution
  evidence. The previous direct stage-process success envelope is retired.
- The Python retry and batch functions use the same path-first convention as
  run. The CLI stage command accepts a stage specification path, not a run
  specification plus stage ID.

## Implementation block

RSC-PB-01 owns the complete execution, authoring, adapter and verification
change. The focused checks are the independent build/embed/retry test,
stage API parity test, diagnostic and benchmark relationship tests, Ruff
and Pyrefly. Full CI and independent review are required before integration.
