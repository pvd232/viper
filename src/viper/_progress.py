"""Present sparse, elapsed-time updates on stderr without polling storage."""

from __future__ import annotations

import os
import sys
import time
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from threading import Event, Lock, Thread


def duration(seconds: float) -> str:
    """Show clock time without fractions or a redundant hours column."""
    minutes, seconds_left = divmod(max(0, int(seconds)), 60)
    hours, minutes = divmod(minutes, 60)
    return (f"{hours}:" if hours else "") + f"{minutes:02d}:{seconds_left:02d}"


def size(value: int) -> str:
    """Express byte counts with binary units."""
    if value < 1024:
        return f"{value} B"
    scaled = float(value)
    for unit in ("KiB", "MiB", "GiB", "TiB", "PiB"):
        scaled /= 1024
        if scaled < 1024:
            break
    return f"{scaled:.1f} {unit}"


class Reporter:
    """Keep the latest observation and emit immediate transitions plus heartbeats."""

    def __init__(self) -> None:
        """Start one monotonic clock for the operation."""
        self.started = self.last = time.monotonic()
        self.phase = self.detail = self.shown = ""
        self.lock = Lock()

    def _write(self, now: float) -> None:
        """A closed terminal must leave the experiment running."""
        suffix = f"  ·  {self.detail}" if self.detail else ""
        try:
            print(
                f"[{duration(now - self.started)}]  {self.phase}{suffix}",
                file=sys.stderr,
                flush=True,
            )
        except (OSError, ValueError):
            pass
        self.last, self.shown = now, self.detail

    def stage(self, phase: str, detail: str = "") -> None:
        """Announce a new phase and discard the previous transfer counters."""
        with self.lock:
            self.phase, self.detail = phase, detail
            self._write(time.monotonic())

    def update(self, detail: str) -> None:
        """Replace the detail shown on the next tick."""
        with self.lock:
            self.detail = detail

    def tick(self, now: float) -> None:
        """Show changing counters every 10s and quiet work every 25s or 60s."""
        with self.lock:
            interval = (
                10
                if self.detail != self.shown
                else (25 if now - self.started < 120 else 60)
            )
            if self.phase and now - self.last >= interval:
                self._write(now)

    def run(self, stop: Event) -> None:
        """Wake for local display only."""
        while not stop.wait(1):
            self.tick(time.monotonic())


_ACTIVE: ContextVar[Reporter | None] = ContextVar("viper_progress", default=None)
_MACHINE: ContextVar[bool] = ContextVar("viper_machine_output", default=False)


@contextmanager
def machine_output(enabled: bool) -> Generator[None]:
    """Keep structured CLI commands quiet even with forced reporting."""
    token = _MACHINE.set(enabled)
    try:
        yield
    finally:
        _MACHINE.reset(token)


def active() -> Reporter | None:
    """Return the current operation's reporter, when enabled."""
    return _ACTIVE.get()


@contextmanager
def reporting(label: str, *, enabled: bool = True) -> Generator[Reporter | None]:
    """Own the heartbeat for the duration of a foreground operation."""
    mode = os.environ.get("VIPER_PROGRESS")
    if (
        not enabled
        or _MACHINE.get()
        or not (mode == "1" or (mode != "0" and sys.stderr and sys.stderr.isatty()))
    ):
        yield None
        return
    reporter = Reporter()
    token = _ACTIVE.set(reporter)
    stop = Event()
    thread = Thread(target=reporter.run, args=(stop,), daemon=True)
    try:
        reporter.stage(label)
        thread.start()
        yield reporter
    except BaseException as error:
        reporter.stage(
            "Interrupted" if isinstance(error, KeyboardInterrupt) else "Failed",
            reporter.phase,
        )
        raise
    finally:
        stop.set()
        if thread.is_alive():
            thread.join()
        _ACTIVE.reset(token)


def transfer(done: int, total: int | None, rate: int) -> str:
    """Report only measured bytes, with estimates when the total is known."""
    parts = [size(done)]
    if total and done <= total:
        parts[0] += f" / {size(total)}  {100 * done / total:.1f}%"
    if rate > 0:
        parts.append(f"{size(rate)}/s")
        if total and total > done:
            parts.append(f"ETA {duration((total - done) / rate)}")
    return "  ·  ".join(parts)
