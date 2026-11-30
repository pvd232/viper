# Unreleased

The current source uses `benchmarks/<benchmark_id>/spec.yaml` and
`experiments/<experiment_id>/variants/<variant_id>/spec.yaml`. Benchmark
results live in their candidate run directories. The catalog supplies
cross-experiment discovery. The benchmark execution API takes the candidate
run path and selects the specification from its frozen plan.

These address changes require newly generated plans; retain earlier immutable
records with their producing release.

The last published preview is [0.5.0b4](0.5.0b4.md).
The stable PyPI release remains [0.4.0](0.4.0.md).
