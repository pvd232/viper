# Publish and select benchmark results

Use `from viper import benchmarks` to keep an explicit selection alongside existing VIPER benchmark evidence. Execution writes the original comparison beside the run. Publication adds a checked copy of its evaluation rules and a content-addressed result to the local workspace. It never changes the selected result. Only an explicit pin changes a selection.

## Publish one result

Run inside a VIPER Git workspace with access to its original evidence and trusted origin.

```python
from viper import benchmarks, execution

confirmation = execution.benchmark(candidate.path)
result = benchmarks.publish(confirmation)
print(result.id)
benchmarks.pin(result)
assert benchmarks.verify() == benchmarks.current() == result
```

A canonical path to an existing `benchmark.result.yaml` also works. Publishing an already confirmed result rechecks the evidence without training the model again. Status must be `verified` or `passed`. A failed criterion disqualifies the result. Publication accepts native execution confirmations, paths and aggregates built by this module. It requires the original receipts and their backing VIPER store. A standalone YAML copy or catalog row is insufficient.

## Aggregate independent seeds

```python
from viper import benchmarks

group = benchmarks.aggregate(confirmations, metric="pearson_delta", reduction="mean")
published = benchmarks.publish(group)
benchmarks.pin(published, name="gnn")
assert benchmarks.current(name="gnn") == published
history = benchmarks.history(name="gnn")
assert history[0].result == benchmarks.verify(name="gnn")
```

Each caller-supplied member receives equal weight. VIPER checks receipt identity, run identity, the full benchmark specification digest and the chosen metric definition. The latter includes its implementation and configuration. The exact mean uses rational representations of the original finite candidate floats. The display value rounds once. The result keeps member order. It rejects repeated receipt or run identities. Distinct runs may use the same seed. The caller determines whether the chosen runs answer the scientific question.

## CLI

```sh
viper benchmarks publish "$receipt"
viper --json benchmarks publish "$first" "$second" "$third" --metric pearson_delta --reduction mean
viper benchmarks pin "$published_id" --name gnn
viper benchmarks current --name gnn
viper benchmarks history --name gnn
viper benchmarks verify --name gnn
viper benchmarks verify "$published_id"
```

Use the returned `id` when pinning. All commands support `--root PATH` after the action, and all APIs accept `root=Path(...)`. Use `viper benchmarks --help` for the command list. An empty selection returns JSON null and an empty history. Verification fails on a missing selection. The CLI emits one JSON document per successful operation and exits nonzero on rejection.

## Layout and configuration

The defaults below can be omitted from `viper.toml`.

```toml
[benchmarks]
directory = "benchmarks"
results = "results"
current = "current.json"
name = "current"
```

| Default location | Meaning |
| --- | --- |
| `benchmarks/<benchmark_id>/spec.yaml` | Original VIPER execution rules. Existing runs keep their original paths. |
| `benchmarks/specifications/<digest>.yaml` | Exact frozen specification bytes, including the test and split references, metric IDs and any criteria. |
| `benchmarks/results/<digest>.json` | Immutable single or grouped result with its evidence references. |
| `benchmarks/current.json` | Default selection pointing to one event by digest. |
| `benchmarks/selections/<name>.json` | Separate head for each additional selection. |
| `benchmarks/history/<digest>.json` | Immutable promotion containing the result ID, selection name and previous event ID. |

Use a relative directory and single-component results, current and name values. Overrides configure the publication tree. The original VIPER execution paths stay fixed. If a project already has a human-maintained `current.json`, choose another filename or a separate name. A conflicting file is rejected. Changing layout settings selects a different location. No records are migrated automatically.

## Verification and recovery

Each read checks the receipt, its original independent confirmation, the publication digest and the stored specification. Reading the current result checks the head and its selected event. History and selection verification walk the entire chain. To restore an earlier choice, pin the corresponding result from history. Readers can still inspect the intervening promotions. Results are never ranked or promoted automatically.

On a local POSIX filesystem, cooperating writers hold a common advisory lock across selection changes. Data is synced before linking immutable records. A single atomic replacement commits a promotion. Interrupted writes can leave unreferenced objects. Only events reachable from a head count toward history. Preserve the publication tree and backing evidence together. Whole-workspace rollback by an administrator and unauthorized concurrent filesystem manipulation fall outside the model. These local publication commands do not push to Git or deploy checkpoints.
