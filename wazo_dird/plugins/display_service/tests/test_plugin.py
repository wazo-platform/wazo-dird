# Copyright 2026 The Wazo Authors  (see the AUTHORS file)
# SPDX-License-Identifier: GPL-3.0-or-later

import unittest
from typing import cast
from unittest.mock import Mock, patch

from hamcrest import assert_that, equal_to

from wazo_dird.plugin_manager import ServiceDependencies
from wazo_dird.plugins.profile_service import cache as cache_module
from wazo_dird.plugins.profile_service.cache import ProfileCache
from wazo_dird.plugins.profile_service.plugin import _ProfileService

from ..plugin import DisplayServicePlugin, _DisplayService

TENANT = '00000000-0000-4000-8000-00000000000a'
BODY = {'name': 'display', 'tenant_uuid': TENANT, 'columns': []}


class TestDisplayWritesEmptyTheCache(unittest.TestCase):
    def setUp(self):
        self.profile_crud = Mock()
        self.profile_crud.list_.return_value = [{'name': 'default'}]
        cache = ProfileCache(ttl=30)
        self.profiles = _ProfileService(self.profile_crud, Mock(), cache)
        self.service = _DisplayService(Mock(), cache)
        self.profiles.get_by_name(TENANT, 'default')
        self.profile_crud.list_.reset_mock()

    def assert_next_read_reaches_the_database(self):
        self.profiles.get_by_name(TENANT, 'default')
        self.profile_crud.list_.assert_called_once_with([TENANT], name='default')

    def test_create(self):
        self.service.create(**BODY)

        self.assert_next_read_reaches_the_database()

    def test_edit(self):
        self.service.edit('d1', [TENANT], **BODY)

        self.assert_next_read_reaches_the_database()

    def test_delete(self):
        self.service.delete('d1', [TENANT])

        self.assert_next_read_reaches_the_database()


class TestDisplayWritesClearAfterTheDatabase(unittest.TestCase):
    def setUp(self):
        self.calls = Mock()
        self.service = _DisplayService(self.calls.crud, self.calls.cache)

    def names(self) -> list[str]:
        return [name for name, _, _ in self.calls.mock_calls]

    def test_create(self):
        self.service.create(**BODY)

        assert_that(self.names(), equal_to(['crud.create', 'cache.clear']))

    def test_edit(self):
        self.service.edit('d1', [TENANT], **BODY)

        assert_that(self.names(), equal_to(['crud.edit', 'cache.clear']))

    def test_delete(self):
        self.service.delete('d1', [TENANT])

        assert_that(self.names(), equal_to(['crud.delete', 'cache.clear']))

    def test_create_answers_the_created_display(self):
        self.calls.crud.create.return_value = {'uuid': 'd1'}

        assert_that(self.service.create(**BODY), equal_to({'uuid': 'd1'}))


class TestDisplayServicePluginLoad(unittest.TestCase):
    def setUp(self):
        self.addCleanup(setattr, cache_module, '_shared_cache', None)
        patcher = patch('wazo_dird.plugins.display_service.plugin.database')
        self.database = patcher.start()
        self.addCleanup(patcher.stop)

    def load(self, ttl: int) -> _DisplayService:
        dependencies = cast(
            ServiceDependencies,
            {'config': {'profile_service': {'cache_ttl': ttl}}},
        )
        return DisplayServicePlugin().load(dependencies)

    def test_a_write_empties_the_shared_cache(self):
        service = self.load(30)
        shared = cache_module.shared_profile_cache(
            {'profile_service': {'cache_ttl': 30}}
        )
        assert shared is not None
        loader = Mock(return_value={'name': 'default'})
        shared.get_or_load(TENANT, 'default', loader)

        service.delete('d1', [TENANT])
        shared.get_or_load(TENANT, 'default', loader)

        assert_that(loader.call_count, equal_to(2))

    def test_a_ttl_of_zero_writes_without_a_cache(self):
        service = self.load(0)

        service.delete('d1', [TENANT])

        self.database.DisplayCRUD.return_value.delete.assert_called_once_with(
            [TENANT], 'd1'
        )
