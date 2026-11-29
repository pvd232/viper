# Unreleased

The published package remains [0.4.0](0.4.0.md). These changes are available
in the current source checkout.

- Import `artifact` from `viper.artifacts`. Select a saved run by its
  `resolved.yaml` path, immutable reference, or catalog artifact. A run selects
  the frozen estimator by default. The execution namespace's prior artifact
  accessors are removed.
- Import immutable artifact values and pointers from `viper.artifact_values`.
- Import `DataRole` from `viper.roles`. The four serialized roles are
  `train`, `validation`, `test`, and `benchmark`. Regenerate active records
  using the current vocabulary; retain historical evidence with its producing
  release.

The [complete cloud workflow](../how-to/cloud-storage.md) shows training,
publication, inference, catalog discovery, and automatic offload.
