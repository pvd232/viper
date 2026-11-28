# PC-PB-01 — Single worker implementation

Status: implementation reconstructed; formal gate and implementation review pending.

Requirement: PC-REQ-01. Dependencies: none.

Context: The private execution worker module duplicates the canonical worker
module. The audited implementations have identical ASTs after excluding
docstrings and exports, and repository searches found no active importer of the
private duplicate. Remove it without modifying the canonical worker.

Target: `src/viper/execution/_process.py` (remove). Preserve
[`src/viper/worker.py`](../../../src/viper/worker.py) and all active tests.

User edit from repository root:

```bash
git rm src/viper/execution/_process.py
```

Activate the project-local environment and execute the ordered checks in
[plan.toml](plan.toml). Inspect the staged diff separately (Git is not a gate
step). The runtime diff must remove only the duplicate module; expected
reduction is 99 physical runtime lines and three model declarations.

Stop: do not begin PC-PB-02 until the deletion, observing tests, typecheck,
documentation and lint results are inspected. The reconstructed implementation commit is listed in [the queue](../QUEUE.md).
No formal gate pass, review approval or completion is asserted by this packet.
