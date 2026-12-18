# Lean reader timeout

Commit `d0f8d65c218ee934f456ae89473902d6856c06e3` gives the six Python calls to the Lean JSON readers 120 seconds each, including startup. This affects test processes only.

The [isolated coordinate check](coordinate.xml) passed on the Mac in 4.23 seconds. The separate [startup experiment](delayed_start.py) inserted 31 seconds before executing the actual Lake binary. It [returned the exact fractions and a missing coordinate](delayed.log) in 33.329 seconds. The new deadline kept the same input and output checks. The changed files on the Mac and CPU VM have [matching digests](after.sha256).

The [earlier combined run](../README.md) remains a separate observation. This focused check covers the changed launch path. The remaining tests were left alone.
