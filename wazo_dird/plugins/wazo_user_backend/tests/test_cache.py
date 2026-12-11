# Copyright 2026 The Wazo Authors  (see the AUTHORS file)
# SPDX-License-Identifier: GPL-3.0-or-later

import threading
import unittest
from concurrent.futures import Future, ThreadPoolExecutor
from unittest.mock import Mock, patch

from hamcrest import assert_that, calling, equal_to, has_length, is_, none, raises

from .. import cache
from ..cache import RefreshingSnapshot
from .executors import ManualExecutor


class Loader:
    def __init__(self) -> None:
        self.calls = 0
        self.error: Exception | None = None

    def __call__(self) -> str:
        self.calls += 1
        if self.error:
            raise self.error
        return f'v{self.calls}'


class TestRefreshingSnapshot(unittest.TestCase):
    def setUp(self) -> None:
        self.now = 1000.0
        self.executor = ManualExecutor()
        self.load = Loader()
        self.cache = self.make(ttl=60)

    def make(self, ttl: float, max_age: float = 600) -> RefreshingSnapshot[str]:
        return RefreshingSnapshot(
            'test',
            self.load,
            ttl,
            self.executor,
            max_age=max_age,
            errors=(ValueError,),
            clock=lambda: self.now,
        )

    def value(self) -> str | None:
        return self.cache.get().value

    def test_cold_get_returns_none_and_starts_one_load(self):
        assert_that(self.value(), is_(none()))
        assert_that(self.value(), is_(none()))
        assert_that(self.executor.queue, has_length(1))

        self.executor.run_all()

        assert_that(self.value(), equal_to('v1'))
        assert_that(self.load.calls, equal_to(1))

    def test_fresh_snapshot_starts_no_load(self):
        self.cache.get()
        self.executor.run_all()
        self.now += 59

        read = self.cache.get()

        assert_that(read.value, equal_to('v1'))
        assert_that(read.stale, equal_to(False))
        assert_that(self.executor.queue, has_length(0))

    def test_stale_snapshot_is_served_while_one_load_runs(self):
        self.cache.get()
        self.executor.run_all()
        self.now += 60

        read = self.cache.get()
        assert_that(read.value, equal_to('v1'))
        assert_that(read.stale, equal_to(True))
        assert_that(self.value(), equal_to('v1'))
        assert_that(self.executor.queue, has_length(1))

        self.executor.run_all()
        read = self.cache.get()
        assert_that(read.value, equal_to('v2'))
        assert_that(read.stale, equal_to(False))

    def test_ttl_counts_from_the_end_of_the_load(self):
        self.cache.get()
        self.now += 30  # the load waits in the queue, then runs
        self.executor.run_all()
        self.now += 59

        self.cache.get()

        assert_that(self.executor.queue, has_length(0))

    def test_failed_load_keeps_the_stale_snapshot_and_waits_one_ttl(self):
        self.cache.get()
        self.executor.run_all()
        self.now += 60
        self.load.error = ValueError('confd down')

        self.cache.get()
        with self.assertLogs(cache.logger, 'ERROR'):
            self.executor.run_all()

        read = self.cache.get()
        assert_that(read.value, equal_to('v1'))
        assert_that(read.stale, equal_to(True))
        self.now += 59
        self.cache.get()
        assert_that(self.executor.queue, has_length(0))
        self.now += 1
        self.cache.get()
        assert_that(self.executor.queue, has_length(1))

    def test_failed_first_load_returns_none_and_waits_one_ttl(self):
        self.load.error = ValueError('confd down')
        self.cache.get()
        self.executor.run_all()

        assert_that(self.value(), is_(none()))
        assert_that(self.executor.queue, has_length(0))

    def test_unexpected_error_is_not_hidden_and_keeps_the_stale_snapshot(self):
        self.cache.get()
        self.executor.run_all()
        self.now += 60
        self.load.error = KeyError('items')
        self.cache.get()
        _, future = self.executor.queue[0]
        self.executor.run_all()

        assert_that(calling(future.result), raises(KeyError))
        read = self.cache.get()
        assert_that(read.value, equal_to('v1'))
        assert_that(read.stale, equal_to(True))

        self.now += 60
        self.load.error = None
        self.cache.get()
        self.executor.run_all()
        assert_that(self.value(), equal_to('v3'))

    def test_a_snapshot_at_its_max_age_is_not_served_and_reloads(self):
        self.cache.get()
        self.executor.run_all()
        self.now += 600  # nobody asked during the night

        assert_that(self.value(), is_(none()))
        assert_that(self.executor.queue, has_length(1))

        self.executor.run_all()
        assert_that(self.value(), equal_to('v2'))

    def test_failed_reloads_serve_the_stale_snapshot_until_its_max_age(self):
        self.cache.get()
        self.executor.run_all()
        self.load.error = ValueError('confd down')

        with self.assertLogs(cache.logger, 'ERROR'):
            for _ in range(9):
                self.now += 60
                self.cache.get()
                self.executor.run_all()
        read = self.cache.get()
        assert_that(read.value, equal_to('v1'))
        assert_that(read.stale, equal_to(True))

        self.now += 60
        assert_that(self.value(), is_(none()))

    def test_a_max_age_below_the_ttl_acts_as_the_ttl(self):
        self.cache = self.make(ttl=60, max_age=10)
        self.cache.get()
        self.executor.run_all()
        self.now += 59

        read = self.cache.get()

        assert_that(read.value, equal_to('v1'))
        assert_that(read.stale, equal_to(False))

    def test_a_shut_down_executor_does_not_block_later_loads(self):
        executor = Mock()
        executor.submit.side_effect = RuntimeError('shut down')
        stopping = RefreshingSnapshot('test', self.load, 60, executor, clock=lambda: 0)

        assert_that(stopping.get().value, is_(none()))
        executor.submit.side_effect = self.executor.submit
        stopping.get()

        assert_that(self.executor.queue, has_length(1))

    def test_a_load_cancelled_at_stop_logs_no_error_and_does_not_block_later_loads(
        self,
    ):
        cancelled: Future[None] = Future()
        cancelled.cancel()
        executor = Mock()
        executor.submit.return_value = cancelled
        stopping = RefreshingSnapshot('test', self.load, 60, executor, clock=lambda: 0)

        with self.assertNoLogs(cache.logger):
            stopping.get()
        executor.submit.return_value = Future()
        stopping.get()

        assert_that(executor.submit.call_count, equal_to(2))

    def test_concurrent_gets_on_a_cold_snapshot_start_one_load(self):
        release = threading.Event()

        def load() -> str:
            self.load()
            release.wait(timeout=5)
            return 'v1'

        pool = ThreadPoolExecutor(max_workers=4)
        self.addCleanup(pool.shutdown)
        self.addCleanup(release.set)
        snapshot = RefreshingSnapshot('test', load, 60, pool, clock=lambda: self.now)
        start = threading.Barrier(8)

        def get_many() -> None:
            start.wait(timeout=5)
            for _ in range(10):
                snapshot.get()

        threads = [threading.Thread(target=get_many) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=5)
        release.set()
        pool.shutdown(wait=True)

        assert_that(self.load.calls, equal_to(1))


class TestSharedExecutor(unittest.TestCase):
    def test_the_pool_is_created_once_with_the_first_size(self):
        with patch.object(cache, '_shared_executor', None):
            first = cache.shared_refresh_executor(3)
            second = cache.shared_refresh_executor(5)

            assert_that(second, is_(first))
            assert_that(first._max_workers, equal_to(3))
            first.shutdown()

    def test_stop_drops_the_queued_loads(self):
        with patch.object(cache, '_shared_executor', None):
            pool = cache.shared_refresh_executor(1)
            release = threading.Event()
            running = pool.submit(release.wait)
            queued = pool.submit(lambda: None)

            cache.stop_refresh_executor()
            release.set()

            assert_that(queued.cancelled(), equal_to(True))
            assert_that(running.result(timeout=5), equal_to(True))
            assert_that(calling(pool.submit).with_args(print), raises(RuntimeError))

    def test_stop_without_a_pool_does_nothing(self):
        with patch.object(cache, '_shared_executor', None):
            cache.stop_refresh_executor()
