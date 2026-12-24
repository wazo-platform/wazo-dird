# Copyright 2014-2026 The Wazo Authors  (see the AUTHORS file)
# SPDX-License-Identifier: GPL-3.0-or-later

import time
import unittest
from concurrent.futures import ALL_COMPLETED
from typing import cast
from unittest.mock import Mock, patch, sentinel

from hamcrest import assert_that, contains_string, equal_to, none, not_

from wazo_dird.helpers import ProfileConfig
from wazo_dird.plugin_manager import ServiceDependencies

from ..plugin import DEFAULT_LOOKUP_LIMIT, LookupServicePlugin, _LookupService


def _deps(deps: dict) -> ServiceDependencies:
    return cast(ServiceDependencies, deps)


class TestLookupServicePlugin(unittest.TestCase):
    def setUp(self):
        self._source_manager = Mock()

    def test_load_no_config(self):
        plugin = LookupServicePlugin()

        self.assertRaises(
            ValueError, plugin.load, {'source_manager': self._source_manager}
        )

    def test_load_no_sources(self):
        plugin = LookupServicePlugin()

        self.assertRaises(ValueError, plugin.load, {'config': sentinel.sources})

    @patch('wazo_dird.plugins.lookup_service.plugin._LookupService')
    def test_that_load_returns_a_service(self, MockedLookupService):
        plugin = LookupServicePlugin()

        service = plugin.load(
            _deps(
                {
                    'source_manager': self._source_manager,
                    'config': sentinel.config,
                    'controller': sentinel.controller,
                }
            )
        )

        assert_that(service, not_(none()))

    @patch('wazo_dird.plugins.lookup_service.plugin._LookupService')
    def test_that_load_injects_config_to_the_service(self, MockedLookupService):
        plugin = LookupServicePlugin()

        service = plugin.load(
            _deps(
                {
                    'config': sentinel.config,
                    'source_manager': self._source_manager,
                    'controller': sentinel.controller,
                }
            )
        )

        MockedLookupService.assert_called_once_with(
            sentinel.config, self._source_manager, sentinel.controller
        )
        assert_that(service, equal_to(MockedLookupService.return_value))

    def test_no_error_on_unload_not_loaded(self):
        plugin = LookupServicePlugin()

        plugin.unload()

    @patch('wazo_dird.plugins.lookup_service.plugin._LookupService')
    def test_that_unload_stops_the_services(self, MockedLookupService):
        plugin = LookupServicePlugin()
        plugin.load(
            _deps(
                {
                    'config': sentinel.config,
                    'source_manager': self._source_manager,
                    'controller': sentinel.controller,
                }
            )
        )

        plugin.unload()

        MockedLookupService.return_value.stop.assert_called_once_with()


def _make_lookup_service() -> _LookupService:
    source_manager = Mock()
    source_manager.get.return_value = None
    return _LookupService(config={}, source_manager=source_manager, controller=Mock())


class TestLookupNullOptions(unittest.TestCase):
    @patch('wazo_dird.plugins.lookup_service.plugin.wait')
    def test_null_options_does_not_crash(self, mock_wait):
        mock_wait.return_value = ([], [])
        service = _make_lookup_service()
        profile = {
            'name': 'test',
            'services': {'lookup': {'sources': [], 'options': None}},
        }

        service.lookup(cast(ProfileConfig, profile), 'tenant', 'alice', 'user-uuid')

        mock_wait.assert_called_once_with([], return_when=ALL_COMPLETED)


TIMING_LOGGER = 'wazo_dird.plugins.lookup_service.plugin.timing'


class TestLookupPerBackendLatency(unittest.TestCase):
    def _service_with_sources(self, *sources: Mock) -> _LookupService:
        source_manager = Mock()
        source_manager.get.side_effect = {s.uuid: s for s in sources}.get
        service = _LookupService(
            config={}, source_manager=source_manager, controller=Mock()
        )
        self.addCleanup(service.stop)
        return service

    @staticmethod
    def _source(name: str, results: list, delay: float = 0.0) -> Mock:
        source = Mock()
        source.name = name
        source.uuid = f'{name}-uuid'

        def search(term, args):
            time.sleep(delay)
            return results

        source.search.side_effect = search
        return source

    @staticmethod
    def _profile(*sources: Mock, **options: float) -> ProfileConfig:
        return cast(
            ProfileConfig,
            {
                'name': 'test',
                'services': {
                    'lookup': {
                        'sources': [{'uuid': s.uuid} for s in sources],
                        'options': options,
                    }
                },
            },
        )

    def _lookup_logs(
        self, service: _LookupService, profile: ProfileConfig
    ) -> list[str]:
        with self.assertLogs(TIMING_LOGGER, level='DEBUG') as logs:
            service.lookup(profile, 'tenant', 'alice', 'user-uuid')
        return [r.getMessage() for r in logs.records]

    def test_logs_status_result_count_and_queue_and_exec_time_per_source(self):
        ldap = self._source('my_ldap', [sentinel.result1, sentinel.result2])
        service = self._service_with_sources(ldap)

        messages = self._lookup_logs(service, self._profile(ldap))

        assert_that(len(messages), equal_to(1))
        assert_that(messages[0], contains_string('my_ldap status=done results=2'))
        assert_that(messages[0], contains_string('queue_ms='))
        assert_that(messages[0], contains_string('exec_ms='))

    def test_a_source_slower_than_the_timeout_is_logged_as_running(self):
        fast = self._source('fast', [sentinel.result])
        slow = self._source('slow', [sentinel.result], delay=0.5)
        service = self._service_with_sources(fast, slow)

        messages = self._lookup_logs(service, self._profile(fast, slow, timeout=0.1))

        assert_that(messages[0], contains_string('fast status=done'))
        assert_that(messages[0], contains_string('slow status=running'))


class TestLookupDefaultLimit(unittest.TestCase):
    def _lookup(self, *sources: Mock) -> list:
        source_manager = Mock()
        source_manager.get.side_effect = list(sources)
        service = _LookupService(
            config={}, source_manager=source_manager, controller=Mock()
        )
        self.addCleanup(service.stop)
        profile = {
            'name': 'test',
            'services': {
                'lookup': {
                    'sources': [{'uuid': f'src-{i}'} for i in range(len(sources))]
                }
            },
        }
        return service.lookup(cast(ProfileConfig, profile), 'tenant', 'alice', 'user')

    @staticmethod
    def _source(results: list) -> Mock:
        source = Mock()
        source.search.return_value = results
        return source

    def test_that_each_source_is_given_the_limit(self):
        source = self._source([])

        self._lookup(source)

        _, args = source.search.call_args[0]
        assert_that(args['limit'], equal_to(DEFAULT_LOOKUP_LIMIT))

    def test_that_the_aggregated_results_are_capped_at_the_limit(self):
        sources = [self._source(list(range(DEFAULT_LOOKUP_LIMIT))) for _ in range(2)]

        results = self._lookup(*sources)

        assert_that(len(results), equal_to(DEFAULT_LOOKUP_LIMIT))

    def test_that_the_cut_keeps_the_results_in_the_profile_order(self):
        count = 10
        per_source = DEFAULT_LOOKUP_LIMIT // count + 1
        sources = [
            self._source([(i, j) for j in range(per_source)]) for i in range(count)
        ]

        results = self._lookup(*sources)

        expected = [(i, j) for i in range(count) for j in range(per_source)]
        assert_that(results, equal_to(expected[:DEFAULT_LOOKUP_LIMIT]))
