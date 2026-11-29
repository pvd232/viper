# Unreleased

The current release is [0.3.0](0.3.0.md).

## Canonical plan, application, and result names

The new Python names distinguish planned work from execution evidence:
`RunPlan` and `RunResult` in `viper.runs`, `RunPlanRef`, `RunResultRef`,
and `StageResultRef` in `viper.references`, and `StageApplication` with its
concrete `DownloadApplication`, `BuildApplication`, `EmbedApplication`,
`TrainApplication`, `EvalApplication`, and `DiagnosticApplication` subclasses
in `viper.stages`. `ComputationApplication` is the common non-Download
application base. `StageApplicationUnion` replaces the ambiguous `Spec` union.
The execution return wrapper in `viper.execution.results` is now
`RunExecutionResult`; its `record` is a `RunResult`.

Update imports, type annotations, and CLI/MCP schema discovery names. The
schema lookup names `RunSpec`, `ResolvedRun`, and `Spec` are replaced by
`RunPlan`, `RunResult`, and `StageApplicationUnion`. The old class aliases
are not retained. Serialized document fields, discriminator values, versions,
paths, and identity algorithms are unchanged by this rename. Historical
immutable evidence is not rewritten. Existing operation names such as
`validate_run_spec` remain unchanged.

## Historical 0.2.0 reference changes

See the [0.2.0 release notes](0.2.0.md) for the complete release scope.

### Snapshot reference imports

Import `StageResultSnapshotRef` from
[`viper.references`](../../src/viper/references.py) in place of
`viper.references.StageResultSnapshot` or `viper.evidence.StageSnapshot`.
The canonical name identifies the existing union of local, Hugging Face, GCS,
and ViperCloud snapshot references. The two old Python aliases are removed.

The alias rename preserves saved JSON/YAML fields and storage behavior.

### Local references use content revisions

`LocalFileRef` and `LocalStageResultSnapshotRef` remove `store_id`.
Local snapshot references identify `workspace / store / commit`; file references
add `path`. Local `commit` is derived from file paths, sizes, and hashes.
Rebuilding the same files at the recorded address preserves their references.
Path confinement, file-size checks, and SHA-256 verification remain in place.

This is an incompatible document change: existing local records require
migration before loading with this version. Original publications and model
pointers remain unchanged. The previous release continues to read original
records; this release contains no compatibility parser or identity-file logic.

The [migration record](store-id-removal-20261018.md) records the inventory,
converted catalog roots, preservation checks, and validation.
