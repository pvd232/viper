"""Shuffle methods per round, calibrate controls outside measurements."""

import time
from statistics import median

tick = time.perf_counter_ns


def sample(f, k=1):
    """Measure average time per execution in nanoseconds."""
    start = tick()
    for _ in range(k):
        f()
    return (tick() - start) / k


def warm(functions, rng, rounds=9):
    """Calibrate loop counts and shuffle execution order within each round."""
    loops = {}
    for name, f in functions.items():
        f()
        loops[name] = max(1, min(200, int(300000 / max(1, sample(f)))))
    times = {name: [] for name in functions}
    for i in range(rounds):
        names = list(functions)
        rng.shuffle(names)
        for name in names:
            times[name].append(sample(functions[name], loops[name]))
    return dict(ns=times, loops=loops)


def choose(funcs, rng):
    """Select a NumPy control on a separate set of pilot rounds."""
    pilot = warm(funcs, rng, 7)
    return min(funcs, key=lambda name: median(pilot["ns"][name])), pilot
