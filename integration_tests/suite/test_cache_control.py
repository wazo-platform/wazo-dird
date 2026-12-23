# Copyright 2026 The Wazo Authors  (see the AUTHORS file)
# SPDX-License-Identifier: GPL-3.0-or-later

from contextlib import contextmanager

from hamcrest import assert_that, equal_to, has_items, none

from .helpers.base import BaseDirdIntegrationTest
from .helpers.constants import VALID_TOKEN_MAIN_TENANT
from .helpers.fixtures import http as fixtures


class TestCacheControl(BaseDirdIntegrationTest):
    asset = 'all_routes'

    @contextmanager
    def profile(self, body):
        profile = self.client.profiles.create(body)
        try:
            yield profile
        finally:
            self.client.profiles.delete(profile['uuid'])

    @contextmanager
    def sources_url(self, source, display):
        body = {
            'name': 'cache_control',
            'display': display,
            'services': {'lookup': {'sources': [source]}},
        }
        with self.profile(body) as profile:
            yield self.url('directories', profile['name'], 'sources')

    @fixtures.display()
    @fixtures.csv_source()
    def test_sources_of_a_profile_stay_fresh_for_the_default_lifetime(
        self, source, display
    ):
        with self.sources_url(source, display) as url:
            response = self.get(url, token=VALID_TOKEN_MAIN_TENANT)

        assert_that(response.status_code, equal_to(200))
        assert_that(
            response.headers.get('Cache-Control'), equal_to('private, max-age=60')
        )
        vary = [value.strip() for value in response.headers['Vary'].split(',')]
        assert_that(vary, has_items('X-Auth-Token', 'Wazo-Tenant'))

    @fixtures.display()
    @fixtures.csv_source()
    def test_a_head_request_gets_the_same_header(self, source, display):
        with self.sources_url(source, display) as url:
            response = self.head(url, token=VALID_TOKEN_MAIN_TENANT)

        assert_that(response.status_code, equal_to(200))
        assert_that(
            response.headers.get('Cache-Control'), equal_to('private, max-age=60')
        )

    @fixtures.display()
    @fixtures.csv_source()
    def test_a_max_age_of_zero_expires_the_response_at_once(self, source, display):
        config = {'rest_api': {'cache_control': {'profile_sources': 0}}}
        with self.dird_with_config(config):
            self.wait_strategy.wait(self.dird)
            with self.sources_url(source, display) as url:
                response = self.get(url, token=VALID_TOKEN_MAIN_TENANT)

        assert_that(response.status_code, equal_to(200))
        assert_that(
            response.headers.get('Cache-Control'), equal_to('private, max-age=0')
        )

    @fixtures.display()
    @fixtures.csv_source()
    def test_a_null_max_age_removes_the_header(self, source, display):
        config = {'rest_api': {'cache_control': {'profile_sources': None}}}
        with self.dird_with_config(config):
            self.wait_strategy.wait(self.dird)
            with self.sources_url(source, display) as url:
                response = self.get(url, token=VALID_TOKEN_MAIN_TENANT)

        assert_that(response.status_code, equal_to(200))
        assert_that(response.headers.get('Cache-Control'), none())

    @fixtures.display()
    @fixtures.csv_source()
    def test_an_unauthenticated_request_stays_uncacheable(self, source, display):
        with self.sources_url(source, display) as url:
            response = self.get(url, token=None)

        assert_that(response.status_code, equal_to(401))
        assert_that(response.headers.get('Cache-Control'), none())

    def test_an_unconfigured_resource_stays_uncacheable(self):
        url = self.url('displays')

        response = self.get(url, token=VALID_TOKEN_MAIN_TENANT)

        assert_that(response.status_code, equal_to(200))
        assert_that(response.headers.get('Cache-Control'), none())

    def test_an_error_response_stays_uncacheable(self):
        url = self.url('directories', 'not-a-profile', 'sources')

        response = self.get(url, token=VALID_TOKEN_MAIN_TENANT)

        assert_that(response.status_code, equal_to(404))
        assert_that(response.headers.get('Cache-Control'), none())
