# Copyright 2026 The Wazo Authors  (see the AUTHORS file)
# SPDX-License-Identifier: GPL-3.0-or-later

import unittest
from typing import cast
from unittest.mock import Mock, patch

from hamcrest import assert_that, calling, equal_to, has_entries, raises

# Bound at import: TestConfig replaces config._DEFAULT_CONFIG while it runs
from wazo_dird.config import _DEFAULT_CONFIG
from wazo_dird.exception import (
    NoSuchDisplay,
    NoSuchProfile,
    NoSuchProfileAPIException,
    NoSuchProfileNameAPIException,
    NoSuchSource,
)
from wazo_dird.plugin_manager import ServiceDependencies

from .. import cache as cache_module
from ..cache import ProfileCache
from ..plugin import ProfileServicePlugin, _ProfileService

TENANT = '00000000-0000-4000-8000-00000000000a'
PROFILE = {
    'uuid': 'p1',
    'name': 'default',
    'tenant_uuid': TENANT,
    'services': {'lookup': {'sources': [{'uuid': 's1', 'name': 'book'}]}},
}


def a_crud() -> Mock:
    crud = Mock()
    crud.list_.return_value = [dict(PROFILE)]
    return crud


class TestGetByNameThroughTheCache(unittest.TestCase):
    def test_a_second_read_does_not_reach_the_database(self):
        crud = a_crud()
        service = _ProfileService(crud, Mock(), ProfileCache(ttl=30))

        service.get_by_name(TENANT, 'default')
        profile = service.get_by_name(TENANT, 'default')

        crud.list_.assert_called_once_with([TENANT], name='default')
        assert_that(profile, equal_to(PROFILE))

    def test_without_a_cache_every_read_reaches_the_database(self):
        crud = a_crud()
        service = _ProfileService(crud, Mock(), None)

        for _ in range(3):
            service.get_by_name(TENANT, 'default')

        assert_that(crud.list_.call_count, equal_to(3))

    def test_an_unknown_profile_raises_on_every_read(self):
        crud = Mock()
        crud.list_.return_value = []
        service = _ProfileService(crud, Mock(), ProfileCache(ttl=30))

        for _ in range(2):
            assert_that(
                calling(service.get_by_name).with_args(TENANT, 'nope'),
                raises(NoSuchProfile),
            )

        assert_that(crud.list_.call_count, equal_to(2))

    def test_the_sources_of_an_unknown_profile_still_answer_unknown_profile(self):
        crud = Mock()
        crud.list_.return_value = []
        service = _ProfileService(crud, Mock(), ProfileCache(ttl=30))

        assert_that(
            calling(service.get_sources_from_profile_name).with_args(TENANT, 'nope'),
            raises(NoSuchProfileNameAPIException),
        )

    def test_the_sources_of_a_profile_come_from_the_cache(self):
        crud = a_crud()
        service = _ProfileService(crud, Mock(), ProfileCache(ttl=30))

        service.get_by_name(TENANT, 'default')
        total, _, sources = service.get_sources_from_profile_name(TENANT, 'default')

        crud.list_.assert_called_once_with([TENANT], name='default')
        assert_that(total, equal_to(1))
        assert_that(sources, equal_to([{'uuid': 's1', 'name': 'book'}]))


class TestProfileWritesEmptyTheCache(unittest.TestCase):
    def setUp(self):
        self.crud = a_crud()
        self.service = _ProfileService(self.crud, Mock(), ProfileCache(ttl=30))
        self.service.get_by_name(TENANT, 'default')
        self.crud.list_.reset_mock()

    def assert_next_read_reaches_the_database(self):
        self.service.get_by_name(TENANT, 'default')
        self.crud.list_.assert_called_once_with([TENANT], name='default')

    def test_create(self):
        self.service.create(name='other', tenant_uuid=TENANT)

        self.assert_next_read_reaches_the_database()

    def test_edit(self):
        self.service.edit('p1', [TENANT], name='default')

        self.assert_next_read_reaches_the_database()

    def test_delete(self):
        self.service.delete('p1', [TENANT])

        self.assert_next_read_reaches_the_database()


class TestProfileWritesClearAfterTheDatabase(unittest.TestCase):
    def setUp(self):
        self.calls = Mock()
        self.service = _ProfileService(self.calls.crud, Mock(), self.calls.cache)

    def names(self) -> list[str]:
        return [name for name, _, _ in self.calls.mock_calls]

    def assert_order(self, crud_call: str) -> None:
        assert_that(self.names(), equal_to([crud_call, 'cache.clear']))

    def test_create(self):
        self.service.create(name='other', tenant_uuid=TENANT)

        self.assert_order('crud.create')

    def test_edit(self):
        self.service.edit('p1', [TENANT], name='default')

        self.assert_order('crud.edit')

    def test_delete(self):
        self.service.delete('p1', [TENANT])

        self.assert_order('crud.delete')

    def test_a_refused_delete_keeps_the_cache(self):
        self.calls.crud.delete.side_effect = NoSuchProfile(uuid='p1')

        assert_that(
            calling(self.service.delete).with_args('p1', [TENANT]),
            raises(NoSuchProfileAPIException),
        )

        assert_that(self.names(), equal_to(['crud.delete']))

    def test_a_refused_create_keeps_the_cache(self):
        self.calls.crud.create.side_effect = NoSuchDisplay(uuid='d1')

        assert_that(
            calling(self.service.create).with_args(name='other', tenant_uuid=TENANT),
            raises(NoSuchDisplay),
        )

        assert_that(self.names(), equal_to(['crud.create']))

    def test_a_refused_edit_keeps_the_cache(self):
        self.calls.crud.edit.side_effect = NoSuchSource(uuid='s1')

        assert_that(
            calling(self.service.edit).with_args('p1', [TENANT], name='default'),
            raises(NoSuchSource),
        )

        assert_that(self.names(), equal_to(['crud.edit']))


class TestDefaultConfig(unittest.TestCase):
    def test_the_default_ttl_is_30_seconds(self):
        assert_that(_DEFAULT_CONFIG['profile_service'], has_entries(cache_ttl=30))


class TestProfileServicePluginLoad(unittest.TestCase):
    def setUp(self):
        self.addCleanup(setattr, cache_module, '_shared_cache', None)
        patcher = patch('wazo_dird.plugins.profile_service.plugin.database')
        self.crud = patcher.start().ProfileCRUD.return_value
        self.addCleanup(patcher.stop)
        self.crud.list_.return_value = [PROFILE]

    def load(self, ttl: int) -> _ProfileService:
        dependencies = cast(
            ServiceDependencies,
            {
                'config': {'profile_service': {'cache_ttl': ttl}},
                'controller': Mock(),
            },
        )
        return ProfileServicePlugin().load(dependencies)

    def test_the_service_reads_through_the_shared_cache(self):
        service = self.load(30)
        service.get_by_name(TENANT, 'default')
        shared = cache_module.shared_profile_cache(
            {'profile_service': {'cache_ttl': 30}}
        )
        assert shared is not None
        loader = Mock()

        shared.get_or_load(TENANT, 'default', loader)

        loader.assert_not_called()
        assert_that(self.crud.list_.call_count, equal_to(1))

    def test_a_ttl_of_zero_gives_no_cache(self):
        service = self.load(0)

        service.get_by_name(TENANT, 'default')
        service.get_by_name(TENANT, 'default')

        assert_that(self.crud.list_.call_count, equal_to(2))
