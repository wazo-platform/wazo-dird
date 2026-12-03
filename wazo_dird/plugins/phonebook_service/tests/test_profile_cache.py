# Copyright 2026 The Wazo Authors  (see the AUTHORS file)
# SPDX-License-Identifier: GPL-3.0-or-later

import unittest
from typing import cast
from unittest.mock import Mock, patch

from hamcrest import assert_that, calling, equal_to, raises

from wazo_dird.database.queries.phonebook import PhonebookKey
from wazo_dird.exception import InvalidPhonebookException
from wazo_dird.plugin_manager import ServiceDependencies
from wazo_dird.plugins.profile_service import cache as cache_module
from wazo_dird.plugins.profile_service.cache import ProfileCache
from wazo_dird.plugins.profile_service.plugin import _ProfileService

from ..plugin import PhonebookServicePlugin, _PhonebookService

TENANT = '00000000-0000-4000-8000-00000000000a'
KEY = PhonebookKey(uuid='00000000-0000-4000-8000-0000000000b1')
BODY = {'name': 'renamed'}


class TestPhonebookWritesEmptyTheCache(unittest.TestCase):
    # A phonebook source takes its phonebook's name, and a phonebook delete
    # cascades to its sources: both change the profiles that list them
    def setUp(self):
        self.profile_crud = Mock()
        self.profile_crud.list_.return_value = [{'name': 'default'}]
        cache = ProfileCache(ttl=30)
        self.profiles = _ProfileService(self.profile_crud, Mock(), cache)
        self.service = _PhonebookService(Mock(), Mock(), cache)
        self.profiles.get_by_name(TENANT, 'default')
        self.profile_crud.list_.reset_mock()

    def assert_next_read_reaches_the_database(self):
        self.profiles.get_by_name(TENANT, 'default')
        self.profile_crud.list_.assert_called_once_with([TENANT], name='default')

    def test_edit(self):
        self.service.edit_phonebook([TENANT], KEY, BODY)

        self.assert_next_read_reaches_the_database()

    def test_delete(self):
        self.service.delete_phonebook([TENANT], KEY)

        self.assert_next_read_reaches_the_database()


class TestPhonebookWritesClearAfterTheDatabase(unittest.TestCase):
    def setUp(self):
        self.calls = Mock()
        self.service = _PhonebookService(
            self.calls.crud, self.calls.contact_crud, self.calls.cache
        )

    def names(self) -> list[str]:
        return [name for name, _, _ in self.calls.mock_calls]

    def test_edit(self):
        self.service.edit_phonebook([TENANT], KEY, BODY)

        assert_that(self.names(), equal_to(['crud.edit', 'cache.clear']))

    def test_delete(self):
        self.service.delete_phonebook([TENANT], KEY)

        assert_that(self.names(), equal_to(['crud.delete', 'cache.clear']))

    def test_edit_answers_the_edited_phonebook(self):
        self.calls.crud.edit.return_value = {'uuid': 'b1', 'name': 'renamed'}

        assert_that(
            self.service.edit_phonebook([TENANT], KEY, BODY),
            equal_to({'uuid': 'b1', 'name': 'renamed'}),
        )

    def test_a_refused_edit_keeps_the_cache(self):
        assert_that(
            calling(self.service.edit_phonebook).with_args([TENANT], KEY, {}),
            raises(InvalidPhonebookException),
        )

        assert_that(self.names(), equal_to([]))

    def test_a_contact_write_keeps_the_cache(self):
        self.service.delete_contact([TENANT], KEY, 'c1')

        assert_that(self.names(), equal_to(['contact_crud.delete']))


class TestPhonebookServicePluginLoad(unittest.TestCase):
    def setUp(self):
        self.addCleanup(setattr, cache_module, '_shared_cache', None)
        patcher = patch('wazo_dird.plugins.phonebook_service.plugin.database')
        self.database = patcher.start()
        self.addCleanup(patcher.stop)

    def load(self, ttl: int) -> _PhonebookService:
        dependencies = cast(
            ServiceDependencies, {'config': {'profile_service': {'cache_ttl': ttl}}}
        )
        return PhonebookServicePlugin().load(dependencies)

    def test_a_write_empties_the_shared_cache(self):
        service = self.load(30)
        shared = cache_module.shared_profile_cache(
            {'profile_service': {'cache_ttl': 30}}
        )
        assert shared is not None
        loader = Mock(return_value={'name': 'default'})
        shared.get_or_load(TENANT, 'default', loader)

        service.delete_phonebook([TENANT], KEY)
        shared.get_or_load(TENANT, 'default', loader)

        assert_that(loader.call_count, equal_to(2))

    def test_a_ttl_of_zero_writes_without_a_cache(self):
        service = self.load(0)

        service.delete_phonebook([TENANT], KEY)

        self.database.PhonebookCRUD.return_value.delete.assert_called_once_with(
            [TENANT], KEY
        )
