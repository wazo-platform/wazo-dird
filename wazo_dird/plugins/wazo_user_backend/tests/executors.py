# Copyright 2026 The Wazo Authors  (see the AUTHORS file)
# SPDX-License-Identifier: GPL-3.0-or-later

from collections.abc import Callable
from concurrent.futures import Future
from typing import Any


def _run(fn: Callable[[], Any], future: Future[Any]) -> None:
    try:
        future.set_result(fn())
    except BaseException as e:  # a Future keeps any error, as an executor does
        future.set_exception(e)


class ManualExecutor:
    """Queues the submitted calls; the test runs them when it wants."""

    def __init__(self) -> None:
        self.queue: list[tuple[Callable[[], Any], Future[Any]]] = []

    def submit(self, fn: Callable[[], Any]) -> Future[Any]:
        future: Future[Any] = Future()
        self.queue.append((fn, future))
        return future

    def run_all(self) -> None:
        while self.queue:
            _run(*self.queue.pop(0))
