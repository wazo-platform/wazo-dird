# Copyright 2026 The Wazo Authors  (see the AUTHORS file)
# SPDX-License-Identifier: GPL-3.0-or-later

import re
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager

from hamcrest import assert_that, contains_exactly, empty, equal_to, has_entries
from requests import HTTPError
from sqlalchemy import text
from wazo_test_helpers import until

from .helpers.base import BaseDirdIntegrationTest

# The suite's default configuration turns the cache off: its classes seed
# profiles around the API. These tests turn it on for themselves.
CACHE_ON = {'profile_service': {'cache_ttl': 300}}

# The profile read's own query; its relationships are other tables
# (dird_profile_service, dird_profile_service_source), not counted here.
PROFILE_READ = re.compile(r'\bFROM dird_profile\b(?!_)')


class TestProfileCache(BaseDirdIntegrationTest):
    asset = 'all_routes'

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.set_log_statement("'all'")

    @classmethod
    def tearDownClass(cls):
        try:
            cls.set_log_statement('DEFAULT')
        finally:
            super().tearDownClass()

    @classmethod
    def set_log_statement(cls, value: str) -> None:
        cls.docker_exec(
            ['psql', '-c', f'ALTER SYSTEM SET log_statement = {value}'],
            service_name='db',
        )
        cls.docker_exec(['psql', '-c', 'SELECT pg_reload_conf()'], service_name='db')

    def setUp(self):
        super().setUp()
        suffix = uuid.uuid4().hex[:8]
        self.phonebook = phonebook = self.client.phonebook.create(
            phonebook_body={'name': f'cache-{suffix}'}
        )
        self.addCleanup(
            self.ignore_404,
            lambda: self.client.phonebook.delete(phonebook_uuid=phonebook['uuid']),
        )
        self.client.phonebook.create_contact(
            phonebook_uuid=phonebook['uuid'],
            contact_body={'firstname': 'Alice', 'number': '1001'},
        )
        self.source = self.client.phonebook_source.create(
            {
                'name': f'cache-book-{suffix}',
                'phonebook_uuid': phonebook['uuid'],
                'searched_columns': ['firstname'],
                'first_matched_columns': ['number'],
                'format_columns': {'name': '{firstname}'},
            }
        )
        self.addCleanup(
            self.ignore_404,
            lambda: self.client.phonebook_source.delete(self.source['uuid']),
        )
        self.display_body = {
            'name': f'cache-display-{suffix}',
            'columns': [{'title': 'Firstname', 'field': 'firstname'}],
        }
        self.display = self.client.displays.create(self.display_body)
        self.addCleanup(
            self.ignore_404, lambda: self.client.displays.delete(self.display['uuid'])
        )
        self.profile_name = f'cache-{suffix}'
        self.profile_body = {
            'name': self.profile_name,
            'display': {'uuid': self.display['uuid']},
            'services': {'lookup': {'sources': [{'uuid': self.source['uuid']}]}},
        }
        self.profile = self.client.profiles.create(self.profile_body)
        # LIFO: the profile goes first, before its display and its source
        self.addCleanup(
            self.ignore_404, lambda: self.client.profiles.delete(self.profile['uuid'])
        )

    @staticmethod
    def ignore_404(delete: Callable[[], None]) -> None:
        # The client is read when the cleanup runs: dird's port moves on restart
        try:
            delete()
        except HTTPError as e:
            if e.response is None or e.response.status_code != 404:
                raise

    def statements_during(self, action: Callable[[], object]) -> list[str]:
        """The statements postgres logged while `action` ran, between markers"""
        marker = uuid.uuid4().hex
        with self.engine.connect() as connection:
            connection.execute(text(f"SELECT 'start-{marker}'"))
        action()
        with self.engine.connect() as connection:
            connection.execute(text(f"SELECT 'end-{marker}'"))

        def logs() -> str:
            return self.asset_cls.database_logs(service_name='db')

        until.true(
            lambda: f'end-{marker}' in logs(),
            timeout=10,
            message='postgres did not log the end marker',
        )
        lines = logs().split('\n')
        start = next(i for i, line in enumerate(lines) if f'start-{marker}' in line)
        end = next(i for i, line in enumerate(lines) if f'end-{marker}' in line)
        return [line for line in lines[start + 1 : end] if 'statement:' in line]

    @contextmanager
    def cache_on(self) -> Iterator[None]:
        with self.dird_with_config(CACHE_ON):
            self.wait_strategy.wait(self.dird)
            yield

    def alice_lookup(self) -> dict:
        return self.lookup('alice', self.profile_name)

    def test_100_lookups_read_the_profile_once(self):
        with self.cache_on():
            statements = self.statements_during(
                lambda: [self.alice_lookup() for _ in range(100)]
            )

        profile_reads = [s for s in statements if PROFILE_READ.search(s)]
        assert_that(len(profile_reads), equal_to(1))

    def test_a_profile_edit_applies_to_the_next_lookup(self):
        with self.cache_on():
            self.alice_lookup()
            assert_that(
                self.alice_lookup()['results'],
                contains_exactly(has_entries(column_values=['Alice'])),
            )

            self.profile_body['services'] = {'lookup': {'sources': []}}
            self.client.profiles.edit(self.profile['uuid'], self.profile_body)

            assert_that(self.alice_lookup()['results'], empty())

    def test_a_display_edit_applies_to_the_next_lookup(self):
        with self.cache_on():
            self.alice_lookup()
            assert_that(self.alice_lookup()['column_headers'], equal_to(['Firstname']))

            self.display_body['columns'] = [
                {'title': 'Given name', 'field': 'firstname'}
            ]
            self.client.displays.edit(self.display['uuid'], self.display_body)

            assert_that(self.alice_lookup()['column_headers'], equal_to(['Given name']))

    def test_a_source_delete_applies_to_the_next_lookup(self):
        with self.cache_on():
            self.alice_lookup()
            assert_that(
                self.alice_lookup()['results'],
                contains_exactly(has_entries(column_values=['Alice'])),
            )

            self.client.phonebook_source.delete(self.source['uuid'])

            assert_that(self.alice_lookup()['results'], empty())

    def profile_source_names(self) -> list[str]:
        response = self.client.directories.list_sources(self.profile_name)
        return [source['name'] for source in response['items']]

    def test_a_phonebook_rename_applies_to_the_next_lookup(self):
        with self.cache_on():
            self.profile_source_names()
            assert_that(self.profile_source_names(), equal_to([self.phonebook['name']]))

            self.client.phonebook.edit(
                phonebook_uuid=self.phonebook['uuid'],
                phonebook_body={'name': f'{self.phonebook["name"]}-renamed'},
            )

            assert_that(
                self.profile_source_names(),
                equal_to([f'{self.phonebook["name"]}-renamed']),
            )

    def test_a_phonebook_delete_applies_to_the_next_lookup(self):
        with self.cache_on():
            self.profile_source_names()
            assert_that(self.profile_source_names(), equal_to([self.phonebook['name']]))

            self.client.phonebook.delete(phonebook_uuid=self.phonebook['uuid'])

            assert_that(self.profile_source_names(), empty())
