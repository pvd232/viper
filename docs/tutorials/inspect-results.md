# Inspect and search completed runs

Run two copies of the CPU experiment, verify their records, restore a model,
and search their measurements. Then publish an observation about the fitted
slope. Run this from the repository root after the
[installation steps](getting-started.md#install-the-repository).

The program imports `study` from the [CPU quickstart](../../examples/cpu_quickstart.py).
`execution.run()` returns each run's record, file path, and immutable reference.
Successful runs enter the local catalog automatically, so `api.lineage` can
look up the verified run by ID. You can also pass a saved result path or an
immutable reference. Python returns the graph and comparison directly.

Catalog queries return pages. The loop follows `next_cursor` until it has read
every indexed measurement. In a fresh workspace, the first run computes twenty
training measurements and the second run reuses that verified stage. The catalog
therefore contains twenty executed measurements. The reuse records link the second
run to the first execution and its original observations.

The two runs can have equal model bytes while their records differ: run IDs,
timestamps, and measurement locations identify separate executions.

Save the complete program as [examples/inspect_results.py](../../examples/inspect_results.py):

```python
"""Run, verify, compare, restore, and query experiments through Python APIs."""

import json
from datetime import UTC, datetime
from pathlib import Path

from examples.cpu_quickstart import study
from viper import api, execution
from viper.artifact_values import StageArtifactRef
from viper.authoring import plan
from viper.catalog import ArtifactQuery, MeasurementQuery, RunQuery, catalog
from viper.inspection import attempt_status
from viper.knowledge import AssertionQuery, JournalAssertion, JournalEvidence, knowledge

if __name__ == "__main__":
    drafts = tuple(plan(experiment=study) for _ in range(2))
    runs = tuple(execution.run(draft) for draft in drafts)
    left, right = runs
    checked = api.verify_run(run=left.path)
    print(f"verified measurements: {checked.measurement_count}")
    print(f"attempt state: {attempt_status(left.journal_path).state}")
    comparison = api.compare_runs(left=left.path, right=right.path)
    print(f"record differences: {len(comparison.changes)}")
    graph = api.lineage(run=checked.run_id)
    print(f"lineage edges: {len(graph.edges)}")

    restored = execution.restore(
        left.reference,
        artifacts=(StageArtifactRef(stage_id="train", artifact_name="model"),),
        output=Path("restored") / f"{checked.run_id}.json",
    )
    model_path = restored.artifacts[0].files[0].path
    weight = json.loads(model_path.read_text(encoding="utf-8"))["weight"]
    print(f"restored weight: {weight:.6f}")

    trusted = frozenset({str(drafts[0].source.repository)})
    refresh = api.catalog_refresh(
        run_paths=tuple(result.path for result in runs),
        trusted_source_repositories=trusted,
    )
    index = catalog()
    print(f"indexed runs: {refresh.accepted}")
    print(
        f"successful runs: {len(index.runs(RunQuery(statuses=('succeeded',))).items)}"
    )
    models = index.artifacts(ArtifactQuery(artifact_names=("model",)))
    print(f"model artifacts: {len(models.items)}")
    query = MeasurementQuery(metric_ids=("mean_squared_error",), limit=7)
    count = 0
    while True:
        page = index.measurements(query)
        count += len(page.items)
        if page.next_cursor is None:
            break
        query = query.model_copy(update={"cursor": page.next_cursor})
    print(f"indexed measurements: {count}")
    selected = index.measurements(MeasurementQuery(run_ids=(checked.run_id,)))
    print(f"selected run measurements: {len(selected.items)}")

    store = knowledge()
    publication = store.publish(
        JournalAssertion(
            assertion_id="fitted_slope",
            kind="observation",
            text=f"Fitted slope: {weight:.6f} for the simulated y = 2x data.",
            evidence=(JournalEvidence(kind="run", reference=left.reference),),
            status="proposed",
            authored_by="experiment_author",
            created_at=datetime.now(UTC),
        )
    )
    index.refresh_knowledge((publication.manifest,))
    observations = index.assertions(AssertionQuery(statuses=("proposed",)))
    print(f"observations: {len(observations.items)}")
```

Run it with:

```bash
python -m examples.inspect_results
```
