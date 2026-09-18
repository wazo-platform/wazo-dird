# Copyright 2016-2026 The Wazo Authors  (see the AUTHORS file)
# SPDX-License-Identifier: GPL-3.0-or-later

import unittest
from unittest.mock import Mock, patch
from unittest.mock import sentinel as s

from hamcrest import assert_that, equal_to

from wazo_dird.exception import InvalidConfigError
from wazo_dird.plugins.base_plugins import LookupArgs

from ..plugin import PhonebookPlugin, make_result_class


class TestDirdPhonebook(unittest.TestCase):
    def setUp(self):
        self.source = PhonebookPlugin()
        self.SourceResult = self.source._SourceResult = make_result_class(
            'test', 'id', None
        )
        self.engine = self.source._search_engine = Mock()

    def test_load_with_phonebook_uuid(self):
        with patch(f'{PhonebookPlugin.__module__}.Session'):
            self.source.load(
                {
                    'config': {
                        'name': 'test-load',
                        'tenant_uuid': '123',
                        'phonebook_uuid': '456',
                    }
                }
            )

    def test_load_with_no_phonebook_uuid(self):
        with patch(f'{PhonebookPlugin.__module__}.Session'):
            with self.assertRaises(InvalidConfigError):
                self.source.load(
                    {'config': {'name': 'test-load', 'tenant_uuid': '123'}}
                )

    def test_that_the_id_is_used_if_supplied(self):
        id_ = self.source._get_phonebook_key(
            s.tenant_uuid, {'phonebook_uuid': "some-uuid"}
        )

        assert_that(id_, equal_to({'uuid': "some-uuid"}))

    def test_with_an_existing_phonebook_by_name(self):
        phonebooks = [
            {'id': 1, 'uuid': 'some-uuid', 'name': 'foo'},
            {'id': 2, 'uuid': 'some-other-uuid', 'name': 'bar'},
        ]

        with patch.object(
            self.source, '_crud', Mock(list=Mock(return_value=phonebooks))
        ):
            id_ = self.source._get_phonebook_key(s.tenant_uuid, {'name': 'bar'})

        assert_that(id_, equal_to({'uuid': 'some-other-uuid'}))

    def test_that_find_first_returns_a_formated_result(self):
        raw_result = self.engine.find_first_contact.return_value = {
            'id': "42",
            'name': 'foobar',
        }

        result = self.source.first_match(s.term)

        assert_that(result, equal_to(self.SourceResult(raw_result)))

    def test_that_find_first_returns_none_when_empty_result(self):
        self.engine.find_first_contact.return_value = None

        result = self.source.first_match(s.term)

        assert_that(result, equal_to(None))

    def test_that_match_all_returns_formatted_results(self):
        raw = {'id': '1', 'number': '555', 'firstname': 'Foo'}
        self.engine.find_contacts_for_extens.return_value = {'555': raw}

        result = self.source.match_all(['555'])

        assert_that(result, equal_to({'555': self.SourceResult(raw)}))

    def test_that_match_all_returns_empty_when_engine_returns_nothing(self):
        self.engine.find_contacts_for_extens.return_value = {}

        assert_that(self.source.match_all(['555']), equal_to({}))

    def test_that_search_forwards_the_limit_to_the_search_engine(self):
        self.engine.find_contacts.return_value = []

        self.source.search(
            'foo', LookupArgs(token=None, user_uuid=None, xivo_user_uuid=None, limit=7)
        )

        self.engine.find_contacts.assert_called_once_with('foo', limit=7)

    def test_that_search_without_a_limit_asks_for_every_contact(self):
        self.engine.find_contacts.return_value = []

        self.source.search('foo')

        self.engine.find_contacts.assert_called_once_with('foo', limit=None)
