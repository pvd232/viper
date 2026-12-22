# Benchmark selection evidence

The source revision `dc3bfee84c49c7eaa9c9fc332315762731261ad6` is a local branch built on the isolated Python sources of VIPER 0.7.6b5. The base is `b2de7e88a6e7e66c45c297fb7aed3509c303cd9d`. These are local development identities. The acceptance run used the native binaries and Python dependencies from the matching release on Linux x86-64. See environment.log and sources.sha256. The checked file set covers the CLI hook, new modules, proof, tests and parity tools.

## Focused checks

Run from the VIPER repository in its activated environment with Lean 4.28.0 on PATH. The replay uses the package under src. The confirmation paths refer to independent benchmark runs in an existing workspace.

```sh
export PYTHONPATH="$PWD/src${PYTHONPATH:+:$PYTHONPATH}"
python -m pytest -v tests/test_benchmark_selection.py
lean lean/BenchmarkSelection.lean
python tools/verify_benchmark_selection.py
python -m viper.cli benchmarks --help
python -m viper.cli execute-benchmark --help
python -m compileall -q src/viper
ruff check src/viper/{_benchmark_cli,_benchmark_store,benchmarks}.py tests/test_benchmark_selection.py tools/verify_benchmark_{selection,receipt}.py
ruff format --check src/viper/{_benchmark_cli,_benchmark_store,benchmarks}.py tests/test_benchmark_selection.py tools/verify_benchmark_{selection,receipt}.py
pyrefly check --python-interpreter-path "$(command -v python)" --search-path src src/viper/{_benchmark_cli,_benchmark_store,benchmarks}.py tests/test_benchmark_selection.py tools/verify_benchmark_{selection,receipt}.py
```

The 36 tests include positive and negative cases. The test fixture supplies decoded observations for storage and policy tests. The live runs below independently exercise the real VIPER verifier. The checker audits the standard transitive Lean axioms for all 24 named theorems. Without a live input, it runs 12 cross-language cases. The additional live publication supplied the thirteenth.

## Live confirmation replay

Run in an isolated workspace where publication and a named selection are intended. Supply absolute paths to the three receipts and the owning source directory in VIPER_SOURCE.

```sh
python "$VIPER_SOURCE/tools/verify_benchmark_receipt.py" "$first"
python -m viper.cli --json benchmarks publish "$first" "$second" "$third" --metric pearson_delta --reduction mean > published.json
id=$(python -c 'import json; print(json.load(open("published.json"))["id"])')
python -m viper.cli --json benchmarks pin "$id" --name g-native > pinned.json
python -m viper.cli --json benchmarks current --name g-native > current.json
python -m viper.cli --json benchmarks history --name g-native > history.json
python -m viper.cli --json benchmarks verify --name g-native > verified.json
python "$VIPER_SOURCE/tools/verify_benchmark_selection.py" --publication published.json
```

The new commands accepted the original independent confirmations, reproduced the exact rational mean and matched the displayed binary64 score. All five CLI commands ran in separate processes. Two promotions of the same grouped result retained distinct events. The previous project default remained byte-identical. A single authentic native confirmation was published and verified separately. Replacing its record failed. The private receipts and identifying values are retained separately from the code patch.

## Interpretation

The Lean model takes independently authenticated receipt identities as input. The verifier checks terminal data, source history, benchmark, artifacts and metric production. The application uses those results and content-addressed specification bytes. The proof interprets a commit as an atomic transition on decoded history, with older objects fixed. Runtime tests exercise hashing, decoding, persistence and concurrency, including failure at replacement. A finite replay cannot prove all Python executions equivalent to Lean. These checks cover the changed functionality on the release baseline. They do not cover a full upstream checkout, unrelated archive tests, CI or deployment.

Retained test and type-checker logs abbreviate machine-specific directory prefixes. Raw logs, native receipts and selected publication files are in the separate private evidence folder. The source hash for cli.py identifies the tested release layout. The repository patch has the same added lines under the preexisting argument parser in the source layout.
