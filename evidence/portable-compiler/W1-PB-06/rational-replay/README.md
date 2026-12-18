# Exact v2 execution and fresh replay

The typed original drives both interpreters. Before checking any numerical shortcut, Lean validates every binding, body and partial operation. An exact fraction, its binary64 encoding and its sign cross the process boundary. An expression keeps one address per syntactic occurrence, one slot per distinct subtree under sharing and a separate cache for each local application.

Run `python -m pytest -q tests/test_portable_{rational_replay,tree,scalar_inputs}.py`. The first run passed 69 cases and rejected a stale inventory with a generic error. Preserving the more specific verification exception fixed the reported reason. The isolated retry of `tests/test_portable_rational_replay.py -k "stale_v2 or hidden_failure"` passed five cases including that failure. The two XML files cover 70 unique passing cases after replacement by test identity.

The reference worker computes two quotients and two means. The shared worker computes one of each. Both keep eleven original occurrences and the exact value 1/3. Tests check fresh process reconstruction, ten authenticated loads per route, forged equal replies and an explicit CPU fallback. General v2 execution currently has only CPU routes.

From the Lean directory run `lake build verifyPortableOutput Portable.Certification.RationalReplay`, `lake env leanchecker -v Portable.Certification.RationalReplay` and `lake env lean VerifyAxioms.lean`. The proofs cover cache reuse under equal keys and equality to the expanded expression when both exact replies pass. Runtime correspondence, storage and process isolation have separate executable tests. Ruff and Pyrefly checked the implementation and replay tests.
