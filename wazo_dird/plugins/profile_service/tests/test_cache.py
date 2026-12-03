# Copyright 2026 The Wazo Authors  (see the AUTHORS file)
# SPDX-License-Identifier: GPL-3.0-or-later

import threading
import unittest
from unittest.mock import Mock

from hamcrest import (
    assert_that,
    calling,
    equal_to,
    has_entries,
    is_not,
    raises,
    same_instance,
)

from wazo_dird import exception

from .. import cache as cache_module
from ..cache import ProfileCache, shared_profile_cache

TENANT_A = '00000000-0000-4000-8000-00000000000a'
TENANT_B = '00000000-0000-4000-8000-00000000000b'


class FakeClock:
    def __init__(self, now: float = 1000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


def a_profile(tenant_uuid: str = TENANT_A, name: str = 'default') -> dict:
    return {
        'name': name,
        'tenant_uuid': tenant_uuid,
        'display': {'uuid': 'd1', 'columns': [{'field': 'name'}]},
        'services': {'lookup': {'sources': [{'uuid': 's1', 'name': 'book'}]}},
    }


class TestProfileCacheTTL(unittest.TestCase):
    def test_a_read_within_the_ttl_reaches_the_loader_once(self):
        clock = FakeClock()
        cache = ProfileCache(ttl=30, clock=clock)
        loader = Mock(return_value=a_profile())

        cache.get_or_load(TENANT_A, 'default', loader)
        clock.now += 29
        cache.get_or_load(TENANT_A, 'default', loader)

        assert_that(loader.call_count, equal_to(1))

    def test_a_read_after_the_ttl_reaches_the_loader_again(self):
        clock = FakeClock()
        cache = ProfileCache(ttl=30, clock=clock)
        loader = Mock(return_value=a_profile())

        cache.get_or_load(TENANT_A, 'default', loader)
        clock.now += 29
        cache.get_or_load(TENANT_A, 'default', loader)
        clock.now += 2
        cache.get_or_load(TENANT_A, 'default', loader)

        assert_that(loader.call_count, equal_to(2))

    def test_a_read_returns_the_loaded_profile(self):
        cache = ProfileCache(ttl=30, clock=FakeClock())

        first = cache.get_or_load(TENANT_A, 'default', Mock(return_value=a_profile()))
        second = cache.get_or_load(TENANT_A, 'default', Mock())

        assert_that(first, equal_to(a_profile()))
        assert_that(second, equal_to(a_profile()))


class TestProfileCacheCopies(unittest.TestCase):
    def test_a_callers_change_does_not_reach_the_cache(self):
        cache = ProfileCache(ttl=30, clock=FakeClock())
        received = cache.get_or_load(
            TENANT_A, 'default', Mock(return_value=a_profile())
        )

        del received['services']
        received['display']['columns'].clear()

        assert_that(
            cache.get_or_load(TENANT_A, 'default', Mock()), equal_to(a_profile())
        )

    def test_the_first_caller_does_not_hold_the_stored_profile(self):
        cache = ProfileCache(ttl=30, clock=FakeClock())
        received = cache.get_or_load(
            TENANT_A, 'default', Mock(return_value=a_profile())
        )

        received['services']['lookup']['sources'].clear()
        received['name'] = 'changed'

        assert_that(
            cache.get_or_load(TENANT_A, 'default', Mock()), equal_to(a_profile())
        )

    def test_two_hits_get_two_copies(self):
        cache = ProfileCache(ttl=30, clock=FakeClock())
        cache.get_or_load(TENANT_A, 'default', Mock(return_value=a_profile()))

        first = cache.get_or_load(TENANT_A, 'default', Mock())
        second = cache.get_or_load(TENANT_A, 'default', Mock())

        assert_that(first, is_not(same_instance(second)))


class TestProfileCacheClear(unittest.TestCase):
    def test_a_read_after_clear_reaches_the_loader(self):
        cache = ProfileCache(ttl=30, clock=FakeClock())
        loader = Mock(return_value=a_profile())

        cache.get_or_load(TENANT_A, 'default', loader)
        cache.clear()
        cache.get_or_load(TENANT_A, 'default', loader)

        assert_that(loader.call_count, equal_to(2))

    def test_a_read_overlapping_a_clear_does_not_store_its_profile(self):
        cache = ProfileCache(ttl=30, clock=FakeClock())
        loaded = threading.Event()
        proceed = threading.Event()
        results = []

        def slow_loader():
            loaded.set()  # the database query has returned
            assert proceed.wait(timeout=5)
            return a_profile()

        reader = threading.Thread(
            target=lambda: results.append(
                cache.get_or_load(TENANT_A, 'default', slow_loader)
            )
        )
        reader.start()
        assert loaded.wait(timeout=5)
        cache.clear()  # a write lands between the query and the store
        proceed.set()
        reader.join(timeout=5)

        assert_that(results, equal_to([a_profile()]))
        loader = Mock(return_value=a_profile(name='new'))
        assert_that(
            cache.get_or_load(TENANT_A, 'default', loader),
            has_entries(name='new'),
        )
        loader.assert_called_once_with()

    def test_a_read_started_after_a_clear_stores_its_profile(self):
        cache = ProfileCache(ttl=30, clock=FakeClock())
        cache.clear()
        loader = Mock(return_value=a_profile())

        cache.get_or_load(TENANT_A, 'default', loader)
        cache.get_or_load(TENANT_A, 'default', loader)

        assert_that(loader.call_count, equal_to(1))


class TestProfileCacheUnknown(unittest.TestCase):
    def test_an_unknown_profile_is_not_cached(self):
        cache = ProfileCache(ttl=30, clock=FakeClock())
        loader = Mock(side_effect=exception.NoSuchProfile(name='nope'))

        for _ in range(2):
            assert_that(
                calling(cache.get_or_load).with_args(TENANT_A, 'nope', loader),
                raises(exception.NoSuchProfile),
            )

        assert_that(loader.call_count, equal_to(2))


class TestProfileCacheKeys(unittest.TestCase):
    def test_two_tenants_keep_their_own_profile(self):
        cache = ProfileCache(ttl=30, clock=FakeClock())
        cache.get_or_load(TENANT_A, 'default', Mock(return_value=a_profile(TENANT_A)))
        cache.get_or_load(TENANT_B, 'default', Mock(return_value=a_profile(TENANT_B)))

        assert_that(
            cache.get_or_load(TENANT_A, 'default', Mock()),
            has_entries(tenant_uuid=TENANT_A),
        )
        assert_that(
            cache.get_or_load(TENANT_B, 'default', Mock()),
            has_entries(tenant_uuid=TENANT_B),
        )

    def test_two_names_of_one_tenant_are_kept_apart(self):
        cache = ProfileCache(ttl=30, clock=FakeClock())
        cache.get_or_load(TENANT_A, 'default', Mock(return_value=a_profile()))
        cache.get_or_load(TENANT_A, 'other', Mock(return_value=a_profile(name='other')))

        assert_that(
            cache.get_or_load(TENANT_A, 'default', Mock()),
            has_entries(name='default'),
        )


class TestSharedProfileCache(unittest.TestCase):
    def setUp(self):
        self.addCleanup(setattr, cache_module, '_shared_cache', None)

    def test_zero_disables_the_shared_cache(self):
        config = {'profile_service': {'cache_ttl': 0}}

        assert_that(shared_profile_cache(config), equal_to(None))

    def test_one_cache_per_process(self):
        config = {'profile_service': {'cache_ttl': 30}}

        assert_that(
            shared_profile_cache(config),
            same_instance(shared_profile_cache(dict(config))),
        )

    def test_the_shared_cache_takes_the_configured_ttl(self):
        config = {'profile_service': {'cache_ttl': 45}}

        cache = shared_profile_cache(config)

        assert cache is not None
        assert_that(cache.ttl, equal_to(45))
