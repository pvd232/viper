# Packed control-fit certification experiment

This directory contains an isolated comparison with the PR 53 checker. It leaves the VIPER and BAMI checkouts untouched. The code uses a single test process, temporary module patches and a pinned fixture. It is unsuitable for use as an authorization service.

## What changed

The reference decoder and observed program objects supply separate gene axes. The observed side checks agreement across all rows before writing one axis. Both sides retain the original binary32 bytes. Every frame includes a fresh nonce and independently represented source, request and observation scopes. The binary data occupy 381,508 bytes for this fit. The JSON equivalent occupies 1,528,442 bytes including delimiters and nonce.

Each trial starts with the same 4,863,170-byte NPZ resident in Python. Its SHA-256 is pinned in the harness. The program bank covers 19 keys and 2,000 genes. All 171 cosine values must match the scalar float64 reference byte for byte. The timed path includes selection, preparation and computation. Reading from disk, compilation, executable pinning, production metric delivery and evidence recording are outside the timer. The fixture derives its expected source by copying the descriptor. Production must authorize the plan independently.

## Measurements

Median elapsed milliseconds on the allocated Taiwan CPU worker. Runs occurred under varying load. Each fresh-process comparison alternates order for 16 pairs. The session experiments start Lean before timing a new fit. The preloaded case also imports the stateless fixture loader once and still checks the file and loader pins on every admission. Compare the three shuffled variants within their own group.

| Work | First run | Replay | Final |
|---|---:|---:| ---: |
| Fresh JSON process, baseline | 294.75 | 193.92 | 190.81 |
| Fresh packed process | 26.11 | 20.65 | 19.79 |
| Running Lean, pipe, fresh fit | 15.06 | 12.53 | 11.53 |
| Running Lean, shared memory, fresh fit | 15.82 | 12.41 | 11.57 |
| Running Lean, shared memory, cached index and full recheck | 5.03 | 3.18 | 3.10 |
| Shuffled comparison, standard loader | 16.88 | 11.36 | 11.51 |
| Shuffled comparison, hash overlaps loader setup | 17.16 | 9.20 | 9.47 |
| Shuffled comparison, preloaded module | 12.99 | 9.14 | 9.12 |
| Certified bank, validate ordered plan and recompute 171 scores | 0.472 | 0.268 | 0.274 |

The three logs are [trials.txt](trials.txt), [replay.txt](replay.txt) and [final.txt](final.txt). The final harness also checks 60 small fixtures against both executables and expected verdicts. All 15 accepts and 45 rejections agreed. The preloaded fit's 95th percentile was 27.02, 11.91 and 9.88 ms across the runs. Treat sub-10 ms as conditional. The first used the same checker before adding more codec lemmas. The replay used the saved Lean source and the Python harness before supplemental differential tests. Each log orders arrays as indicated by its headings. The median total can differ from the sum of the component medians.

A fresh process includes Lean startup. A session keeps one checker alive. Its shared variant uses a private Linux memfd, one outstanding request and a read into Lean memory. This still copies bytes. The simple pipe performed similarly on first admission. The 401 repeated sweeps use an immutable lookup from one full check and compare the ordered key pairs with one fixed plan. They recompute every score. This measures reuse under fixed assumptions and excludes production diagnostic bookkeeping.

## Proof and limits

[PackedFit.lean](PackedFit.lean) imports the original typed profile and coverage theorems. For an accepted full payload, `full_ER01` constructs an admitted bank for its decoded frame, proves that the original batch checker accepts its projected observations and proves the all-keys contract for the collected lookup. It covers absent keys. `word_roundtrip`, `u32_roundtrip`, `label_roundtrip` and `vector_roundtrip` check individual encoding units. A formal inverse for the assembled frame, Python encoder correspondence, external source authorization, process and transport behavior, and actual metric entry remain separate obligations. The test program supports this profile's positive full and partial observations. Other production modes stay with the original checker.

The trusted fixture has no concurrent callers or loader mutation. The module preload variant requires a suitable stateless loader. The shared transport assumes exclusive access to the buffer until the response. Those assumptions constrain integration.

## Replay

Use an allocated Linux worker with the PR 53 checkout at `$PWD/review`, its compiled Lean probe and Lake objects in `review/lean/.lake/build`, the matching BAMI loader and the original NPZ. The script requires the exact reference probe digest embedded in [benchmark.py](benchmark.py). A different build requires independent identification. Lean 4.28.0, CPython 3.14.6 and NumPy 2.5.5 were used. Temporary native compiler output uses executable RAM storage under `/dev/shm`. The script runs assertions and refuses optimized Python. The recorded run streamed the same program through stdin with the Lean text supplied inline.

```bash
source "$VIPER_ENV/bin/activate"
test "$(command -v python)" = "$VIPER_ENV/bin/python" || exit 1
export BAMI_ROOT FIT_PATH LEAN_BIN
export PYTHONPATH="$PWD/review/src:$BAMI_ROOT/src"
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
export BLIS_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
python -B "$PROTOTYPE/benchmark.py"
```

Set `VIPER_ENV` to the project virtual environment, `PROTOTYPE` to this directory, `BAMI_ROOT` to the BAMI checkout, `FIT_PATH` to the original NPZ and `LEAN_BIN` to the toolchain bin directory. The experiment includes no artifact data, environment or compiled dependency copies.
