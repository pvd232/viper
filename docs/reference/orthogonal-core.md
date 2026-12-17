# VIPER class consolidation

The 612 original Python class declarations at `1b7d8c06` have 566 distinct destinations in this candidate. Eighteen groups account for the reduction of 46. Each original declaration has its own entry in [the crosswalk](ontology-map.csv), including the paths to all 2,007 original annotated fields. Filter on a nonempty `original` column for that population. [The earlier inventory](ontology-legacy.csv) covers the 574 classes from `e3ac9674`.

The starting implementation at `02ffe779` had 624 declarations. It had added 12 classes after the 612-class baseline. This change replaces 58 declarations with 11, leaving **577** classes and 1,961 directly annotated fields. One of the 12 additions, `ArtifactRef`, now owns selections previously represented by `MeasurementAddress`. This accounts for the difference between 566 destinations and 577 total classes. Counts exclude test classes, generic instantiations created by Python and type aliases. They measure shared implementation. Further reductions require a separate design argument.

## Model

An application binds a definition to named inputs. An assignment fixes its position and authorization. An execution identifies the actual starts. A result pairs an execution position with its fields. Verification has a result of its own. A logical reference identifies the immutable owner and the selection within it. An empty selector means the whole owner. Traversal of references yields lineage.

| Source | Shared owner | Fact preserved |
| --- | --- | --- |
| Four groups of request wrappers | `APIModel`, `PathRequest`, `RunRequest`, `VerificationRequest` | The handler determines the operation. Validation still applies to each request. |
| Nineteen operation replies | `OperationResult`, `PageResult`, `CompletedRun`, `ValidatedStage` | Each operation fixes its literal tag and payload type. |
| Six catalog and knowledge page declarations | `Page[Item]` | Ordered items and continuation cursor |
| Eight file-backed document references | `DocumentRef[Kind]` | Role, SHA-256, byte count and storage location |
| Six environment and image declarations | `GCEEnvironment`, `LocalEnvironment`, `GCEProvisioningRef` | Lockfile type and image kind |
| Plan and run comparisons | `Change`, `RunDiff` | Ordered path changes with both run IDs |
| Named stage output and restore selector | `StageArtifactRef` | The pair of stage ID and output name used for selection before publication |
| Worker observation and projected wrappers | `ObservationModel[Outcome]` and `DiagnosticRecord` | Original call order, bindings, outcomes and both executions |
| Numerical address | `ArtifactRef` | Registered result plus named field, or sealed history plus original position |

Thirty-seven of the 58 retired class declarations retain useful Python names as typed specializations. For example, a plan reference binds the role to `run_spec`. A result reference binds it to `resolved_run`. The receiving validator rejects the wrong role even when the location and bytes match. The API exposes identifiers such as `SearchRunsSuccess` while generated Pydantic class names stay private. Distinct operation schemas and runtime parameterizations still exist.

## Ownership and use

* A multi-output stage produces one result. Two names selecting identical values remain distinct.
* A sealed training stream owns its observation order. A filtered catalog page must preserve the original ordinal. `Measurement` remains the row accepted from the stage, including epoch, step, and time. Its logical numerical result is `MetricResult`. An observation independently published before sealing keeps its own reference.
* A standalone metric returns a whole result. Select a named field with `ref.select("same_minus_swapped")`. A diagnostic needs a whole result to verify its definition, provenance and requested field.
* `record.observation(name)` returns the worker's original row. `record.select(name)` requires a published history and returns a durable reference. The producing file and run coordinates remain in the evidence. A selector alone cannot supply them.
* `portable.cite(locator)` authenticates a physical publication. Use logical references for `portable.load`, `portable.audit` and diagnostic membership. The former reads registered data. The audit rechecks the recorded inputs and computation. Physical evidence and lookup paths remain separate from numerical identity.

These changes deliberately break callers that import retired wrapper classes or pass physical file locations as results. Historical tables describe schema decisions. They provide no runtime conversion of old records.

## Verification boundary

`Ontology.Migration` checks the source and destination layouts of each explicit consolidation and proves uniqueness of the source keys. A retained layout preserves its original ordered field projection. The migration witness connects an accepted source to its destination. The check covers declared names, order and destinations. Business logic, Pydantic validation, nested evidence traversal and numerical behavior require executable tests. A layout proof alone cannot guarantee any of those.

From a development checkout containing both historical commits, run the following commands.

```sh
python tools/generate_library.py --verify-history
python -m pytest -q tests/test_portable_routing.py tests/test_public_api.py tests/test_api_json.py
```

To test BAMI, import this checkout's VIPER package alongside BAMI's source. Run `python scripts/check_ontology.py PATH_TO_STUDY_ZIP` in BAMI. It exercises the recorded rational values, both pinned serializations, named selection, SQLite reload, pair groups, omission groups and report citations. For source-level parity run BAMI's restart report with the original input directory and packed archive, then replay it in a new process. Distinct runs have fresh execution identities. Compare the two measurement streams and the two reference streams byte for byte.
