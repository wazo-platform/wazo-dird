# Copyright 2026 The Wazo Authors  (see the AUTHORS file)
# SPDX-License-Identifier: GPL-3.0-or-later

from typing import Any

from hamcrest import (
    assert_that,
    contains_exactly,
    empty,
    equal_to,
    has_entries,
    has_length,
)
from requests.exceptions import ConnectionError, HTTPError

from wazo_dird.exception import WazoConfdError

from ..plugin import WazoUserPlugin
from ..schemas import contact_list_param_schema
from .confd_fake import make_user
from .plugin_case import SnapshotPluginTestCase


def _user(user_id: int, firstname: str, lastname: str | None) -> dict[str, Any]:
    user = make_user(user_id, firstname, lastname or '', str(1000 + user_id))
    user['lastname'] = lastname  # the directory view sends null, not ''
    return user


# ties on the first name, on the case, and on accents; user 4 has no lastname
# and ties with user 8 on its first name: confd's SQL order puts user 8 first
USERS = [
    _user(1, 'Zoe', 'Zimmer'),
    _user(2, 'anna', 'Martin'),
    _user(3, 'Anna', 'Bernard'),
    _user(4, 'Émile', None),
    _user(5, 'Élodie', 'Dubois'),
    _user(6, 'Bob', 'Éclair'),
    _user(7, 'Bob', 'Abel'),
    _user(8, 'émile', 'Zed'),
]


def listing(**query: str) -> dict[str, Any]:
    """The parameters dird gives to the listing for this query string."""
    return contact_list_param_schema.load(query)


class TestListContacts(SnapshotPluginTestCase):
    users = USERS

    def ids(self, plugin: WazoUserPlugin, **query: str) -> list[Any]:
        result = plugin.list_contacts(**listing(**query))
        return [user['id'] for user in result['items']]

    def test_listing_is_what_confd_lists(self) -> None:
        live, cached = self.make_plugin(ttl=0), self.make_loaded_plugin()
        everyone = ','.join(user['uuid'] for user in USERS)
        some = ','.join(USERS[i]['uuid'] for i in (6, 1, 3))
        queries: list[dict[str, str]] = [
            {},
            {'offset': '0', 'order': 'firstname'},
            {'order': 'lastname'},
            {'direction': 'desc'},
            {'order': 'lastname', 'direction': 'desc'},
            {'limit': '3'},
            {'limit': '3', 'offset': '2'},
            {'limit': '3', 'offset': '4'},
            {'limit': '2', 'offset': '6', 'order': 'lastname', 'direction': 'desc'},
            {'offset': '5'},
            {'offset': '100'},
            {'limit': '100'},
            {'uuid': everyone},
            {'uuid': some},
            {'uuid': some, 'order': 'lastname'},
            {'uuid': some, 'direction': 'desc'},
            {'uuid': everyone, 'limit': '3', 'offset': '2'},
            {'uuid': everyone, 'limit': '2', 'offset': '6', 'direction': 'desc'},
            {'uuid': some, 'offset': '5'},
            {'uuid': everyone, 'limit': '2', 'offset': '1', 'order': 'lastname'},
            {'uuid': f'{some},{some},nope'},
            {'uuid': ''},
        ]
        for query in queries:
            with self.subTest(query=query):
                assert_that(
                    cached.list_contacts(**listing(**query)),
                    equal_to(live.list_contacts(**listing(**query))),
                )

    def test_names_sort_without_case_nor_accents_and_empty_ones_last(self) -> None:
        plugin = self.make_loaded_plugin()

        assert_that(self.ids(plugin), contains_exactly(3, 2, 7, 6, 5, 8, 4, 1))
        assert_that(
            self.ids(plugin, order='lastname'), contains_exactly(7, 3, 5, 6, 2, 8, 1, 4)
        )
        assert_that(
            self.ids(plugin, direction='desc'), contains_exactly(1, 8, 4, 5, 7, 6, 3, 2)
        )

    def test_items_have_the_fields_confd_sends(self) -> None:
        plugin = self.make_loaded_plugin()

        result = plugin.list_contacts(**listing(limit='1', order='lastname'))

        assert_that(result['items'], contains_exactly(USERS[6]))

    def test_the_listing_changes_after_the_ttl(self) -> None:
        plugin = self.make_loaded_plugin()
        assert_that(self.ids(plugin, limit='1'), contains_exactly(3))
        self.confd.users.append(_user(9, 'Aaron', 'Zed'))

        self.now += 59
        assert_that(self.ids(plugin, limit='1'), contains_exactly(3))
        self.now += 2
        self.reload(plugin)
        assert_that(self.ids(plugin, limit='1'), contains_exactly(9))

    def test_what_the_snapshot_cannot_reproduce_asks_confd(self) -> None:
        plugin = self.make_loaded_plugin()
        uuid = USERS[0]['uuid']
        queries: list[dict[str, str]] = [
            {'search': 'anna'},
            {'uuid': uuid, 'search': 'anna'},
            {'uuid': uuid, 'recurse': 'true'},
            {'uuid': uuid, 'firstname': 'Zoe'},
            {'firstname': 'Bob'},
            {'lastname': 'Abel'},
            {'recurse': 'true'},
            {'limit': '0'},
        ]
        for query in queries:
            with self.subTest(query=query):
                self.confd.calls.clear()
                params = listing(**query)

                result = plugin.list_contacts(**params)

                assert_that(
                    self.confd.calls, contains_exactly({'view': 'directory', **params})
                )
                assert_that(result, equal_to(self.confd.users_list(**params)))

    def test_unknown_uuids_match_nothing_and_a_repeated_one_gives_one_user(
        self,
    ) -> None:
        plugin = self.make_loaded_plugin()
        known = USERS[0]['uuid']
        unknown = '00000000-0000-0000-0000-00000000ffff'
        # confd matches the text exactly: no trimming
        batches = [f'{unknown},{known},{known},{unknown}', f'{known} ,{unknown}']

        assert_that(self.ids(plugin, uuid=batches[0]), contains_exactly(1))
        assert_that(self.ids(plugin, uuid=batches[1]), empty())

    def test_ttl_0_or_extra_search_params_ask_confd(self) -> None:
        plugins = {
            'ttl 0': lambda: self.make_plugin(ttl=0),
            'extra params': lambda: self.make_plugin(
                extra_search_params={'context': 'inside'}
            ),
        }
        for name, make in plugins.items():
            for query in ({}, {'uuid': USERS[0]['uuid']}):
                with self.subTest(plugin=name, query=query):
                    self.confd.calls.clear()
                    params = listing(**query)

                    make().list_contacts(**params)

                    self.executor.run_all()
                    assert_that(self.confd.snapshot_loads(), empty())
                    assert_that(
                        self.confd.listings(),
                        contains_exactly({'view': 'directory', **params}),
                    )

    def test_an_empty_search_is_a_plain_listing(self) -> None:
        # confd takes an empty search for no search
        live, cached = self.make_plugin(ttl=0), self.make_loaded_plugin()
        self.confd.calls.clear()

        result = cached.list_contacts(**listing(search=''))

        assert_that(self.confd.calls, empty())
        assert_that(result, equal_to(live.list_contacts(**listing(search=''))))

    def test_an_unknown_parameter_asks_confd(self) -> None:
        plugin = self.make_plugin()

        plugin.list_contacts(**listing(), context='inside')

        self.executor.run_all()
        assert_that(self.confd.snapshot_loads(), empty())
        assert_that(
            self.confd.listings(),
            contains_exactly(has_entries(view='directory', context='inside')),
        )

    def test_a_failed_first_load_asks_confd_and_waits_a_ttl(self) -> None:
        self.confd.snapshot_failure = ConnectionError('confd is down')
        plugin = self.make_plugin()

        assert_that(self.ids(plugin), contains_exactly(3, 2, 7, 6, 5, 8, 4, 1))
        self.executor.run_all()
        assert_that(self.ids(plugin), contains_exactly(3, 2, 7, 6, 5, 8, 4, 1))

        assert_that(self.confd.snapshot_loads(), has_length(1))
        assert_that(self.confd.listings(), has_length(2))

    def test_a_confd_failure_is_a_wazo_confd_error(self) -> None:
        plugin = self.make_plugin(ttl=0)
        errors: list[Exception] = [
            ConnectionError('confd is down'),
            HTTPError('500 Server Error'),
            ValueError('not json'),
            TypeError('bad error body'),
        ]
        for error in errors:
            with self.subTest(error=error):
                self.confd.failure = error

                with self.assertRaises(WazoConfdError) as raised:
                    plugin.list_contacts(**listing())

                assert_that(raised.exception.status_code, equal_to(503))
                assert_that(
                    raised.exception.details,
                    has_entries(original_error=str(error)),
                )

    def test_another_error_is_not_hidden(self) -> None:
        plugin = self.make_plugin(ttl=0)
        self.confd.failure = KeyError('a bug')

        with self.assertRaises(KeyError):
            plugin.list_contacts(**listing())
