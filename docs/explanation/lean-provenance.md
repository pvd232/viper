# A Lean core for VIPER

## What runs today

The [diagnostic worker](../../src/viper/_workers/diagnostic.py) starts with a
fixed metric, an ordered list of requests and one authenticated source. Two
independent workers each call Lean twice during initialization. One request
checks every distinct assignment. The other checks the complete bank. Each
worker closes its checker before scoring. The parent compares the results
before publication and again on reload.

| Claim | Implementation and boundary |
|---|---|
| Encoding preserves the frame and the acceptance decision. | [FrameCodec](../../lean/FrameCodec.lean) proves the Lean round trip. [Transport](../../lean/Probe.lean) verifies operation and length. The Python encoder must emit those bytes. |
| A different combination of certified rows can reuse their evidence. | [CertifiedEntry](../../lean/CertifiedEntry.lean) proves entry equivalence. [MetricSignature](../../lean/MetricSignature.lean) checks the ordered roles and joint rule for every distinct request. Missing or disallowed keys stop the plan before scoring. |
| Each occurrence still belongs to the original measurement. | [Diagnostic](../../lean/Diagnostic.lean) requires the original field and both bindings before comparing outcomes. The [plot](../../src/viper/visualization.py) projects the reloaded measurements in their original order. Python owns actual entry, recording and rendering. |

A sample match gives evidence for that sample. Reuse across arbitrary keys
requires coverage of the complete admitted bank. A different source, loader,
metric, policy or authorization starts a new check. A new numerical kernel
needs its own proof or explicit per-result comparison against a reference.
Recording an environment cannot establish the reduction order of a BLAS call.

## Proposal for the rest of VIPER

Use Lean to define one decision for each provenance claim. Keep storage,
scheduling, device execution and display in their native runtimes. Have the
library release pin the checker, the wire layout and the generated Python
bindings together. Refuse a different release at the reader boundary. Retain
the original release to replay its artifacts.

| Order | Lean decision | Python boundary and removal criterion |
|---|---|---|
| 1. Metric and diagnostic | One typed description of source, assignment, execution, outcome and projection. | Generate the Python wire types and rejection fixtures from that description. Retire handwritten field lists when codec round trips and adversarial tests pass. |
| 2. Run and stage | A frozen plan permits this transition for this attempt and these exact inputs. | [Run records](../../src/viper/runs.py) supply observations. Replace duplicate checks in [plan verification](../../src/viper/_verification/plan.py) after matching both accepted and rejected fixtures. |
| 3. Artifact and reuse | Consumption follows a verified producer edge. Reuse preserves the input identities, code and numerical contract. | [File identity](../../src/viper/_file_identity.py) authenticates bytes. Prove reuse under a fixed observation. Test replacement, replay and interrupted publication before removing repeat work. |
| 4. Benchmark and reporting | Every aggregate follows from authorized measurements, a declared selection rule and ordered field references. | Store occurrence references once. Render tables and charts from that projection. Test reordered, duplicated, missing and equal-valued substitutions. |

Start the next migration with a shared occurrence type. Keep the measurement
and verification executions independent. Derive the diagnostic field by
ordinal so a third copy of the score can be removed. Use the current
[occurrence tests](../../tests/test_bound_measurement.py) and
[comparison tests](../../tests/test_bound_verification.py) as the acceptance
boundary. Measure bytes, peak memory, initialization, steady-state calls,
publication and reload separately. Remove the superseded implementation in
the same release as its replacement.
