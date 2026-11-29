# PC-PB-07 — Completion and provenance

Baseline: 3ebcb2abbe732084d85852ae0fe5e4c4f15b5ce7.

Merge the two computation specification bases into ComputationSpec; preserve
the concrete scientific specification contracts. Use StageResult, DownloadResult,
and ComputationResult. Replace the duplicate result dispatch with direct
construction of ComputationResult. Preserve execution, reuse, failure, input
closure, measurement, and independent confirmation evidence.

Working-tree validation on Python 3.14.6:

- Pyrefly: zero errors (18 suppressed, 184 warnings not shown).
- Ruff docstring, lint, and format checks: passed.
- Protocol, dispatch, diagnostic, config, output, documentation, public API,
  public inventory, metric provenance, and offload tests: 200 passed, 7 subtests.
- Six focused provenance/verification tests: passed, including the
  executed/reused/independently confirmed artifact case, mismatched result kind,
  severed reuse relationships, forged closure, repeated attempt snapshots,
  and download receipt binding.
- Real failed-attempt retry and manual catalog reuse: 2 passed.
- Build, train, and eval fixture YAML reserialization: exact byte equality
  with pre-change fixture files.

Runtime diff from the baseline: 136 fewer lines. No old result or specification
class aliases remain in the active source. Historical serialized readers are
retained for the final release cleanup. A concurrent metric-decorator cast edit
was found at commit time and excluded from this commit. Validation was run on
the working tree, not an isolated committed candidate. No full-suite gate,
formal acceptance receipt, or independent implementation approval is asserted.
Review the implementation commit before accepting the block.
