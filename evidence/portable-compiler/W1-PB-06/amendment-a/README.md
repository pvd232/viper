# Milestone I and the Amendment A handoff

This branch combines the PB-06 checked selection and v2 replay commits with the scientific results candidate from f95361c and its five pending edits as read from the isolated scientific results checkout. The source manifest fixes this integration. The earlier checkout stays intact. The approval history for PB-01 through PB-05 remains separate. The accepted planning split is e5bc4457. This feature branch carries the Amendment A candidate for evaluation.

The [twelve findings](obligations.json) map to explicit metric operands and fields (MR-01), independently saved questions (DIAG-01), exact decisions and summaries (DIAG-02), and projection of saved findings into report cells (RPT-01). The [design audit](am-audit.json) covered 67 obligations, 49 requirements, 54 verifiers, 36 blocks and 266 test references across both packages. It checked coverage of the declarations. Execution and formal acceptance require their own evidence.

Run `python -m pytest -q tests/test_portable_{scientific,metric_reuse,result_artifact,retention,uses,graph_trace,sharing_replay}.py` for the 58 integration cases. Use `lake build verifyPortableOutput Portable.Certification.Scientific Portable.Certification.RationalReplay Portable.Certification.Planning`, `lake env leanchecker -v Portable.Certification.Scientific Portable.Certification.Planning Portable.Certification.RationalReplay` and `lake env lean VerifyAxioms.lean` from the Lean directory. The Mac run used Lean 4.37.0, Python 3.14.10, Ruff and Pyrefly.

The scientific metric records use schema 3 with exact operands. Earlier result archives retain their original interpreters. Recheck any consumer before a migration. No GPU, Linux, general framework or release acceptance follows from these CPU checks.
