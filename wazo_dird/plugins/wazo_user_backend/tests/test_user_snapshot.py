# Copyright 2026 The Wazo Authors  (see the AUTHORS file)
# SPDX-License-Identifier: GPL-3.0-or-later

from collections.abc import Callable
from typing import Any
from unittest.mock import patch

from hamcrest import (
    assert_that,
    contains_exactly,
    contains_inanyorder,
    contains_string,
    empty,
    equal_to,
    has_entries,
    has_length,
)
from requests.exceptions import ConnectionError

from wazo_dird.plugins.base_plugins import LookupArgs

from .. import plugin as plugin_module
from ..cache import Executor
from ..plugin import WazoUserPlugin
from ..schemas import contact_list_param_schema
from .confd_fake import LOAD_PARAMS, make_user
from .plugin_case import SnapshotPluginTestCase

PLUGIN_LOGGER = 'wazo_dird.plugins.wazo_user_backend.plugin'

USERS = [
    make_user(1, 'Zoe', 'Zimmer', '1001'),
    make_user(2, 'Paul', 'àccent', '1002'),
    make_user(3, 'Louis-Jean', '', '1003'),
    make_user(4, 'Anna', 'Alvarez', '1004'),
]


class TestUserSnapshot(SnapshotPluginTestCase):
    users = USERS

    def ids(self, plugin: WazoUserPlugin, term: str) -> list[Any]:
        return [result.fields['id'] for result in plugin.search(term)]

    def test_search_gives_the_same_users_as_asking_confd(self) -> None:
        for columns in (
            ['firstname', 'lastname', 'full_name'],
            ['lastname'],
            ['exten'],
        ):
            live = self.make_plugin(
                {'wazo_user_backend': {'contacts_cache_ttl': 0}},
                searched_columns=columns,
            )
            cached = self.make_loaded_plugin(
                {'wazo_user_backend': {'contacts_cache_ttl': 60}},
                searched_columns=columns,
            )
            for term in [
                'paul',
                'PAUL',
                'Paul à',
                'àccent',
                'accent',
                'louis',
                'zimmer',
                '1002',
                '',
                'zzz',
            ]:
                with self.subTest(columns=columns, term=term):
                    assert_that(cached.search(term), equal_to(live.search(term)))

    def test_search_gives_the_first_users_up_to_the_limit(self) -> None:
        live = self.make_plugin({'wazo_user_backend': {'contacts_cache_ttl': 0}})
        cached = self.make_loaded_plugin({})
        args = LookupArgs(token=None, user_uuid=None, xivo_user_uuid=None, limit=2)

        for plugin in (live, cached):
            results = plugin.search('', args)
            assert_that(
                [result.fields['id'] for result in results], contains_exactly(4, 2)
            )

    def test_search_orders_users_as_confd_does_with_an_empty_or_null_lastname(
        self,
    ) -> None:
        live = self.make_plugin({'wazo_user_backend': {'contacts_cache_ttl': 0}})
        cached = self.make_loaded_plugin({})

        # SQL order by NULLIF(lastname, ''), without case nor accents: the users
        # without a lastname last
        assert_that(self.ids(cached, ''), contains_exactly(4, 2, 1, 3))
        assert_that(self.ids(live, ''), contains_exactly(4, 2, 1, 3))

        self.confd.users.append({**USERS[0], 'id': 5, 'uuid': 'u5', 'lastname': None})
        self.now += 100
        self.reload(cached)
        assert_that(self.ids(cached, '')[-2:], contains_exactly(3, 5))

    def test_search_needs_a_match_on_a_column_confd_searches(self) -> None:
        self.confd.users[0] = {**USERS[0], 'voicemail_number': '8000'}
        columns = ['firstname', 'voicemail_number', 'display']
        formats = {'display': '{firstname} X{exten}'}
        live = self.make_plugin(
            {'wazo_user_backend': {'contacts_cache_ttl': 0}},
            searched_columns=columns,
            format_columns=formats,
        )
        cached = self.make_loaded_plugin(
            {}, searched_columns=columns, format_columns=formats
        )

        # confd searches neither the voicemail number nor the formatted columns
        for term in ('8000', 'x1001', 'zoe', 'louis'):
            with self.subTest(term=term):
                assert_that(self.ids(cached, term), equal_to(self.ids(live, term)))
        assert_that(self.ids(cached, '8000'), empty())
        assert_that(self.ids(cached, 'louis'), contains_exactly(3))

    def test_5000_users_load_in_one_page_by_default(self) -> None:
        self.confd.users = [
            make_user(i, 'First', f'Last{i:05d}', str(20000 + i)) for i in range(5000)
        ]
        plugin = self.make_loaded_plugin({})

        assert_that(self.ids(plugin, 'last04999'), contains_exactly(4999))
        assert_that(self.ids(plugin, 'first'), has_length(5000))

        assert_that(
            self.confd.snapshot_loads(),
            contains_exactly({**LOAD_PARAMS, 'limit': 5000, 'offset': 0}),
        )

    def load_changing_after_the_first_page(
        self, change: Callable[[], Any]
    ) -> WazoUserPlugin:
        """A plugin that loaded 5 users in pages of 2, with `change` made once the
        first page is read."""
        self.confd.users = [make_user(i, 'First', f'L{i}', str(i)) for i in range(1, 6)]
        users_list = self.confd.users_list
        changed = False

        def users_list_then_change(**params: Any) -> dict[str, Any]:
            nonlocal changed
            result = users_list(**params)
            if params.get('offset') == 0 and not changed:
                changed = True
                change()
            return result

        self.client.users.list.side_effect = users_list_then_change
        return self.make_loaded_plugin(
            {'wazo_user_backend': {'contacts_cache_page_size': 2}}
        )

    def test_a_user_deleted_during_the_load_does_not_hide_another(self) -> None:
        # the next page starts one user later: user 3 is not read
        plugin = self.load_changing_after_the_first_page(
            lambda: self.confd.users.pop(0)
        )

        assert_that(self.ids(plugin, 'first'), contains_inanyorder(2, 3, 4, 5))

    def test_a_user_created_during_the_load_is_read(self) -> None:
        # "10" sorts between "1" and "2": the pages already read shift
        plugin = self.load_changing_after_the_first_page(
            lambda: self.confd.users.append(make_user(10, 'First', 'New', '10'))
        )

        assert_that(self.ids(plugin, 'first'), contains_inanyorder(1, 2, 3, 4, 5, 10))

    def test_a_user_with_two_extensions_keeps_its_main_extension(self) -> None:
        # confd's directory view gives one row per extension of the main line;
        # only the row of the main extension has an exten
        user = make_user(1, 'Zoe', 'Zimmer', '1001')
        no_exten = {**user, 'exten': None}
        for order, rows in (
            ('no exten last', [user, no_exten]),
            ('no exten first', [no_exten, user]),
        ):
            with self.subTest(order):
                self.confd.users = rows
                plugin = self.make_loaded_plugin({}, searched_columns=['exten'])
                self.confd.calls.clear()

                found = plugin.search('1001')
                favorites = plugin.list([user['uuid']])

                assert_that(
                    [r.fields['exten'] for r in found], contains_exactly('1001')
                )
                assert_that(
                    [r.fields['exten'] for r in favorites], contains_exactly('1001')
                )
                assert_that(self.confd.calls, empty())

    def test_a_lookup_with_confd_down_finds_nothing_and_logs_an_error(self) -> None:
        plugin = self.make_plugin({'wazo_user_backend': {'contacts_cache_ttl': 0}})
        self.confd.failure = ConnectionError('confd is down')

        with self.assertLogs('wazo_dird.plugins.wazo_user_backend.plugin', 'ERROR'):
            assert_that(plugin.search('paul'), empty())

    def test_favorites_with_confd_down_find_nothing_and_log_an_error(self) -> None:
        plugin = self.make_plugin({'wazo_user_backend': {'contacts_cache_ttl': 0}})
        self.confd.failure = ConnectionError('confd is down')

        with self.assertLogs('wazo_dird.plugins.wazo_user_backend.plugin', 'ERROR'):
            assert_that(plugin.list([USERS[0]['uuid']]), empty())

    def test_each_request_served_from_a_stale_snapshot_logs_at_info(self) -> None:
        plugin = self.make_loaded_plugin({})
        self.now += 61

        with self.assertLogs(
            'wazo_dird.plugins.wazo_user_backend.plugin', 'INFO'
        ) as logs:
            plugin.search('paul')
            plugin.list_contacts(**contact_list_param_schema.load({}))
            plugin.list([USERS[0]['uuid']])

        stale = [line for line in logs.output if 'stale' in line]
        assert_that(stale, has_length(3))

    def test_the_load_pool_size_comes_from_the_configuration(self) -> None:
        sizes = []

        def executor(workers: int) -> Executor:
            sizes.append(workers)
            return self.executor

        with patch(
            'wazo_dird.plugins.wazo_user_backend.plugin.shared_refresh_executor',
            executor,
        ):
            self.make_plugin({})
            self.make_plugin({'wazo_user_backend': {'contacts_cache_load_workers': 3}})

        assert_that(sizes, contains_exactly(2, 3))

    def test_stopping_dird_stops_the_load_pool(self) -> None:
        plugin = self.make_plugin({})

        with patch(
            'wazo_dird.plugins.wazo_user_backend.plugin.stop_refresh_executor'
        ) as stop, patch('wazo_dird.plugins.wazo_user_backend.plugin.registry'):
            plugin.unload()

        stop.assert_called_once_with()

    def test_a_cold_lookup_asks_confd_and_loads_in_the_background(self) -> None:
        plugin = self.make_plugin({})

        assert_that(self.ids(plugin, 'paul'), contains_exactly(2))
        assert_that(self.ids(plugin, 'zoe'), contains_exactly(1))
        assert_that(self.confd.searched(), has_length(2))
        assert_that(self.executor.queue, has_length(1))

        self.executor.run_all()
        self.confd.calls.clear()
        assert_that(self.ids(plugin, 'paul'), contains_exactly(2))
        assert_that(self.confd.calls, empty())

    def test_favorites_are_listed_from_the_snapshot(self) -> None:
        plugin = self.make_loaded_plugin({})
        self.confd.calls.clear()

        results = plugin.list([USERS[0]['uuid'], USERS[3]['uuid'], USERS[0]['uuid']])

        assert_that([r.fields['id'] for r in results], contains_exactly(4, 1))
        assert_that(self.confd.calls, empty())

    def test_favorites_unknown_to_the_snapshot_are_not_listed_nor_asked(self) -> None:
        plugin = self.make_loaded_plugin({})
        self.confd.users.append(make_user(5, 'Paula', 'New', '1005'))
        self.confd.calls.clear()

        results = plugin.list(
            [USERS[0]['uuid'], 'u-unknown', self.confd.users[-1]['uuid']]
        )

        assert_that([r.fields['id'] for r in results], contains_exactly(1))
        assert_that(self.confd.calls, empty())

    def test_favorites_without_a_snapshot_have_confd_order_across_batches(
        self,
    ) -> None:
        plugin = self.make_plugin({'wazo_user_backend': {'contacts_cache_ttl': 0}})
        favorites = [USERS[0]['uuid'], USERS[3]['uuid']]

        with patch.object(plugin_module, 'LIST_BATCH_SIZE', 1):
            ids = [r.fields['id'] for r in plugin.list(favorites)]

        # Alvarez, Zimmer
        assert_that(ids, contains_exactly(4, 1))
        assert_that(self.confd.calls, has_length(2))

    def test_extra_search_params_turn_the_cache_off_with_a_warning(self) -> None:
        with self.assertLogs(
            'wazo_dird.plugins.wazo_user_backend.plugin', 'WARNING'
        ) as logs:
            plugin = self.make_plugin({}, extra_search_params={'context': 'inside'})

        assert_that(
            logs.output,
            contains_exactly(
                'WARNING:wazo_dird.plugins.wazo_user_backend.plugin:'
                'my_test_xivo: extra_search_params disable the user cache'
            ),
        )
        assert_that(self.ids(plugin, 'paul'), contains_exactly(2))
        assert_that(
            self.confd.searched(),
            contains_exactly(has_entries(context='inside', search='paul')),
        )
        self.executor.run_all()
        assert_that(self.confd.snapshot_loads(), empty())

    def test_no_extra_search_params_load_with_a_ttl(self) -> None:
        configs: list[dict[str, Any]] = [{}, {'extra_search_params': {}}]
        for config in configs:
            with self.subTest(config=config):
                plugin = self.make_plugin({}, **config)

                assert_that(self.ids(plugin, 'paul'), contains_exactly(2))
                assert_that(self.executor.queue, has_length(1))
                self.executor.run_all()

    def test_a_ttl_below_a_second_is_accepted(self) -> None:
        plugin = self.make_loaded_plugin(
            {'wazo_user_backend': {'contacts_cache_ttl': 0.5}}
        )
        self.confd.calls.clear()

        self.now += 0.4
        self.ids(plugin, 'paul')
        assert_that(self.confd.calls, empty())
        self.now += 0.2
        self.ids(plugin, 'paul')
        self.executor.run_all()

        assert_that(self.confd.snapshot_loads(), has_length(1))

    def test_a_negative_or_zero_ttl_turns_the_cache_off(self) -> None:
        for ttl in (-5, 0):
            with self.subTest(ttl=ttl):
                self.confd.calls.clear()
                plugin = self.make_plugin(
                    {'wazo_user_backend': {'contacts_cache_ttl': ttl}}
                )

                assert_that(self.ids(plugin, 'paul'), contains_exactly(2))

                self.executor.run_all()
                assert_that(self.confd.snapshot_loads(), empty())
                assert_that(self.confd.searched(), has_length(1))

    def test_an_invalid_cache_setting_logs_a_warning_and_uses_the_default(
        self,
    ) -> None:
        for key, value in (
            ('contacts_cache_ttl', 'abc'),
            ('contacts_cache_max_age', None),
            ('contacts_cache_page_size', 0),
            ('contacts_cache_page_size', 'abc'),
            ('contacts_cache_load_workers', 0),
        ):
            with self.subTest(key=key, value=value):
                self.confd.calls.clear()
                with self.assertLogs(PLUGIN_LOGGER, 'WARNING') as logs:
                    plugin = self.make_plugin({'wazo_user_backend': {key: value}})

                assert_that(logs.output, contains_exactly(contains_string(key)))
                plugin.search('paul')
                self.executor.run_all()
                assert_that(
                    self.confd.snapshot_loads(),
                    contains_exactly({**LOAD_PARAMS, 'limit': 5000, 'offset': 0}),
                )

    def test_an_invalid_cache_setting_is_reported_by_each_source(self) -> None:
        invalid = {'wazo_user_backend': {'contacts_cache_page_size': 0}}
        with self.assertLogs(PLUGIN_LOGGER, 'WARNING') as logs:
            self.make_plugin(invalid)
            self.make_plugin(invalid)

        assert_that(logs.output, has_length(2))
