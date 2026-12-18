# Milestone I paper checkpoint

The tested implementation is the first revision in identity.txt. The next three lines bind its source, proof and test trees. The remaining lines identify the exact declaration, executable and tools. The 23 test symbols from RAT-01 through RAT-03 and GPU-03 expanded into 28 passing cases on Apple silicon. The XML replaces the machine name with the platform.

From the project environment, run `python -m pytest -p no:cacheprovider -q $(cat evidence/portable-compiler/W1-PB-06/paper/milestone-cases.txt)` after building the native modules and the Lean checker. Companion directories packed, workers, rational-replay and amendment-a retain the implementation-specific evidence. This checkpoint covers the CPU work used by the paper. Independent approval of Amendment A, installation, device tests, cross-host agreement and release remain open.
