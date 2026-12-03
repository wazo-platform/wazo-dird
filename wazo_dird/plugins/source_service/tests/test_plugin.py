# Copyright 2026 The Wazo Authors  (see the AUTHORS file)
# SPDX-License-Identifier: GPL-3.0-or-later

import unittest
from typing import cast
from unittest.mock import Mock

from hamcrest import assert_that, equal_to, same_instance

from wazo_dird.database.queries.source import SourceBody
from wazo_dird.plugin_manager import ServiceDependencies
from wazo_dird.plugins.profile_service import cache as cache_module
from wazo_dird.plugins.profile_service.cache import ProfileCache
from wazo_dird.plugins.profile_service.plugin import _ProfileService

from ..plugin import SourceServicePlugin, _SourceService

TENANT = '00000000-0000-4000-8000-00000000000a'
BODY = cast(SourceBody, {'name': 'book', 'tenant_uuid': TENANT})


class TestSourceWritesEmptyTheCache(unittest.TestCase):
    def setUp(self):
        self.profile_crud = Mock()
        self.profile_crud.list_.return_value = [{'name': 'default'}]
        cache = ProfileCache(ttl=30)
        self.profiles = _ProfileService(self.profile_crud, Mock(), cache)
        self.service = _SourceService(Mock(), Mock(), cache)
        self.profiles.get_by_name(TENANT, 'default')
        self.profile_crud.list_.reset_mock()

    def assert_next_read_reaches_the_database(self):
        self.profiles.get_by_name(TENANT, 'default')
        self.profile_crud.list_.assert_called_once_with([TENANT], name='default')

    def test_create(self):
        self.service.create('phonebook', **BODY)

        self.assert_next_read_reaches_the_database()

    def test_edit(self):
        self.service.edit('phonebook', 's1', [TENANT], BODY)

        self.assert_next_read_reaches_the_database()

    def test_delete(self):
        self.service.delete('phonebook', 's1', [TENANT])

        self.assert_next_read_reaches_the_database()


class TestSourceWritesClearAfterTheDatabase(unittest.TestCase):
    def setUp(self):
        self.calls = Mock()
        self.service = _SourceService(
            self.calls.crud, self.calls.source_manager, self.calls.cache
        )

    def names(self) -> list[str]:
        return [name for name, _, _ in self.calls.mock_calls]

    def test_create(self):
        self.service.create('phonebook', **BODY)

        assert_that(self.names(), equal_to(['crud.create', 'cache.clear']))

    def test_edit(self):
        self.service.edit('phonebook', 's1', [TENANT], BODY)

        assert_that(
            self.names(),
            equal_to(['crud.edit', 'source_manager.invalidate', 'cache.clear']),
        )

    def test_delete(self):
        self.service.delete('phonebook', 's1', [TENANT])

        assert_that(self.names(), equal_to(['crud.delete', 'cache.clear']))

    def test_the_answers_are_unchanged(self):
        self.calls.crud.create.return_value = {'uuid': 's1'}
        self.calls.crud.edit.return_value = {'uuid': 's1', 'name': 'b'}

        assert_that(self.service.create('phonebook', **BODY), equal_to({'uuid': 's1'}))
        assert_that(
            self.service.edit('phonebook', 's1', [TENANT], BODY),
            equal_to({'uuid': 's1', 'name': 'b'}),
        )


class TestSourceServicePluginLoad(unittest.TestCase):
    def setUp(self):
        self.addCleanup(setattr, cache_module, '_shared_cache', None)

    def load(self, ttl: int) -> _SourceService:
        dependencies = cast(
            ServiceDependencies,
            {
                'config': {'profile_service': {'cache_ttl': ttl}},
                'source_manager': Mock(),
            },
        )
        return SourceServicePlugin().load(dependencies)

    def test_the_service_empties_the_shared_cache(self):
        service = self.load(30)

        assert_that(
            service._profile_cache,
            same_instance(
                cache_module.shared_profile_cache(
                    {'profile_service': {'cache_ttl': 30}}
                )
            ),
        )

    def test_a_ttl_of_zero_gives_no_cache(self):
        assert_that(self.load(0)._profile_cache, equal_to(None))
