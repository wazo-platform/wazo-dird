# Copyright 2026 The Wazo Authors  (see the AUTHORS file)
# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

import logging
import math
import threading
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from time import monotonic
from typing import Any, Generic, Protocol, TypeVar

logger = logging.getLogger(__name__)

T = TypeVar('T')


class Executor(Protocol):
    def submit(self, fn: Callable[[], Any], /) -> Future[Any]:
        ...


@dataclass(frozen=True)
class CacheRead(Generic[T]):
    value: T | None
    stale: bool = False


class RefreshingSnapshot(Generic[T]):
    """A value loaded in the background and reloaded once it is older than `ttl`.

    `get` never waits: it returns the current value, stale or not, or None once
    the value is `max_age` old. One load at a time; a failed load keeps the
    previous value. A `max_age` below `ttl` acts as `ttl`.
    """

    def __init__(
        self,
        name: str,
        load: Callable[[], T],
        ttl: float,
        executor: Executor,
        max_age: float = math.inf,
        errors: tuple[type[Exception], ...] = (),
        clock: Callable[[], float] = monotonic,
    ) -> None:
        self._name = name
        self._load = load
        self._ttl = ttl
        self._max_age = max(max_age, ttl)
        self._executor = executor
        self._errors = errors
        self._clock = clock
        self._value: T | None = None
        self._loaded_at = 0.0
        self._next_load = 0.0
        self._pending: Future[Any] | None = None
        self._lock = threading.Lock()

    def get(self) -> CacheRead[T]:
        with self._lock:
            idle = self._pending is None or self._pending.done()
            if idle and self._clock() >= self._next_load:
                try:
                    self._pending = self._executor.submit(self._reload)
                except RuntimeError:  # the executor is shut down: dird is stopping
                    pass
                else:
                    self._pending.add_done_callback(self._log_unexpected_error)
            value = self._value
            age = self._clock() - self._loaded_at
        if value is None or age >= self._max_age:
            return CacheRead(None)
        return CacheRead(value, stale=age >= self._ttl)

    def _reload(self) -> None:
        started = self._clock()
        try:
            value = self._load()
        except self._errors as e:
            logger.error('%s: cannot load the users: %s', self._name, e)
        else:
            logger.debug('%s: loaded in %.2f s', self._name, self._clock() - started)
            with self._lock:
                self._value = value
                self._loaded_at = self._clock()
        finally:
            with self._lock:
                # from the end of the load, so a slow or failed one is not restarted at once
                self._next_load = self._clock() + self._ttl

    def _log_unexpected_error(self, future: Future[Any]) -> None:
        if future.cancelled():  # dird is stopping: `_reload` never ran
            return
        if (error := future.exception()) is not None:
            logger.error('%s: load failed', self._name, exc_info=error)


_shared_executor: ThreadPoolExecutor | None = None
_shared_executor_lock = threading.Lock()


def shared_refresh_executor(workers: int) -> ThreadPoolExecutor:
    """The load pool of every source; its size is the one of the first call."""
    global _shared_executor
    with _shared_executor_lock:
        if _shared_executor is None:
            _shared_executor = ThreadPoolExecutor(
                max_workers=workers, thread_name_prefix='wazo-user-cache'
            )
        return _shared_executor


def stop_refresh_executor() -> None:
    """Drops the queued loads: at exit, Python would run them all first."""
    with _shared_executor_lock:
        if _shared_executor is not None:
            _shared_executor.shutdown(wait=False, cancel_futures=True)
