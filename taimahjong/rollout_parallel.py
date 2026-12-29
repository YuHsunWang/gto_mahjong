"""Optional fork-based parallelism for independent rollout calls.

Every sampled world's terminal distribution is resolved from that world's own
random stream, so the calls are independent and their results do not depend
on where or in which order they run. :func:`run_calls` keeps the original
order, so a parallel run returns exactly what the serial loop would.

Parallelism is off (one worker) unless :func:`set_workers` raises it; the web
server does at startup. It uses ``fork`` because the calls close over
policies and calibration tables that cannot be pickled; children inherit them
and send back only their results. Without ``fork`` the calls run serially.
"""

from __future__ import annotations

import multiprocessing
import signal
import threading
import warnings
from typing import Callable, Sequence, TypeVar

T = TypeVar("T")

# Below this many calls a fork costs more than it saves.
MIN_PARALLEL_CALLS = 32
_CHUNKS_PER_WORKER = 4

_workers = 1
_lock = threading.Lock()
_calls: Sequence[Callable[[], object]] | None = None


def set_workers(count: int) -> None:
    """Use up to ``count`` processes per batch; 1 turns parallelism off."""
    global _workers
    _workers = max(1, int(count))


def workers() -> int:
    return _workers


def _child_init() -> None:
    # A forked worker never forks again.
    global _workers
    _workers = 1
    # The web server handles these signals itself and a fork inherits that, so
    # the pool's SIGTERM would be swallowed and the pool would wait forever.
    # Ctrl-C reaches the whole process group; the parent decides when to stop.
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    signal.signal(signal.SIGINT, signal.SIG_IGN)


def _run_chunk(bounds: tuple[int, int]) -> list[object]:
    start, stop = bounds
    assert _calls is not None
    return [_calls[index]() for index in range(start, stop)]


def run_calls(
    calls: Sequence[Callable[[], T]], min_parallel: int | None = None,
) -> list[T]:
    """Return ``[call() for call in calls]``, across forked workers when enabled.

    ``min_parallel`` is the fewest calls worth a fork (default
    MIN_PARALLEL_CALLS); lower it for long calls.

    Only one batch runs in parallel at a time; a batch that arrives while
    another is running (another thread) runs serially instead of waiting.
    """
    global _calls
    count = min(_workers, len(calls))
    if (
        count < 2
        or len(calls) < (MIN_PARALLEL_CALLS if min_parallel is None else min_parallel)
        or "fork" not in multiprocessing.get_all_start_methods()
        or not _lock.acquire(blocking=False)
    ):
        return [call() for call in calls]
    try:
        pieces = min(len(calls), count * _CHUNKS_PER_WORKER)
        edges = [len(calls) * index // pieces for index in range(pieces + 1)]
        chunks = list(zip(edges, edges[1:]))
        _calls = calls
        with warnings.catch_warnings():
            # Forking a threaded server warns about locks held by other
            # threads; the children only run already-imported pure Python.
            warnings.simplefilter("ignore", DeprecationWarning)
            context = multiprocessing.get_context("fork")
            with context.Pool(count, initializer=_child_init) as pool:
                parts = pool.map(_run_chunk, chunks)
                # Let the workers leave by themselves rather than by signal: one
                # that is still starting has not reset its handlers yet.
                pool.close()
                pool.join()
    finally:
        _calls = None
        _lock.release()
    return [result for part in parts for result in part]  # type: ignore[misc]
