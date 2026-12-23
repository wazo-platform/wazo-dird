# Copyright 2026 The Wazo Authors  (see the AUTHORS file)
# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

import logging
from typing import Any

import pytest
from flask import Flask
from flask.testing import FlaskClient
from flask_restful import Api, Resource

from wazo_dird.http_cache import (
    CACHE_CONTROL_CONFIG_KEY,
    add_cache_control,
    sanitized_max_ages,
)


class Cacheable(Resource):
    cache_control_key = 'cacheable'

    def get(self) -> dict[str, Any]:
        return {'hello': 'world'}

    def post(self) -> tuple[dict[str, Any], int]:
        return {'hello': 'world'}, 201


class Expired(Resource):
    cache_control_key = 'expired'

    def get(self) -> dict[str, Any]:
        return {'hello': 'world'}


class Unregistered(Resource):
    cache_control_key = 'unregistered'

    def get(self) -> dict[str, Any]:
        return {'hello': 'world'}


class Undeclared(Resource):
    def get(self) -> dict[str, Any]:
        return {'hello': 'world'}


@pytest.fixture
def client() -> FlaskClient:
    app = Flask(__name__)
    api = Api(app)
    api.add_resource(Cacheable, '/cacheable')
    api.add_resource(Expired, '/expired')
    api.add_resource(Unregistered, '/unregistered')
    api.add_resource(Undeclared, '/undeclared')
    app.config[CACHE_CONTROL_CONFIG_KEY] = {'cacheable': 3600, 'expired': 0}
    app.after_request(add_cache_control)
    return app.test_client()


def test_a_cached_response_varies_on_the_token_and_the_tenant(client):
    response = client.get('/cacheable')

    assert {'X-Auth-Token', 'Wazo-Tenant'} <= set(response.vary)


def test_a_head_request_gets_the_header_of_its_get(client):
    response = client.head('/cacheable')

    assert response.headers['Cache-Control'] == 'private, max-age=3600'


def test_a_resource_configured_to_zero_expires_immediately(client):
    response = client.get('/expired')

    assert response.headers['Cache-Control'] == 'private, max-age=0'


def test_a_resource_absent_from_the_configuration_gets_no_header(client):
    response = client.get('/unregistered')

    assert 'Cache-Control' not in response.headers


def test_a_resource_declaring_no_key_gets_no_header(client):
    response = client.get('/undeclared')

    assert 'Cache-Control' not in response.headers


def test_a_non_get_method_gets_no_header(client):
    response = client.post('/cacheable')

    assert 'Cache-Control' not in response.headers


def test_an_unrouted_request_gets_no_header(client):
    response = client.get('/unknown')

    assert 'Cache-Control' not in response.headers


def test_a_wrong_method_on_a_routed_url_gets_no_header(client):
    response = client.delete('/cacheable')

    assert response.status_code == 405
    assert 'Cache-Control' not in response.headers


@pytest.mark.parametrize('value', [-1, 'an hour', 3.5, True])
def test_sanitized_max_ages_drops_invalid_values_with_a_warning(value, caplog):
    with caplog.at_level(logging.WARNING):
        assert sanitized_max_ages({'profile_sources': value}) == {}

    assert 'not a non-negative number of seconds' in caplog.text


def test_sanitized_max_ages_drops_null_silently(caplog):
    with caplog.at_level(logging.WARNING):
        assert sanitized_max_ages({'profile_sources': None}) == {}

    assert caplog.text == ''


def test_sanitized_max_ages_keeps_valid_values():
    assert sanitized_max_ages({'profile_sources': 3600, 'other': 0}) == {
        'profile_sources': 3600,
        'other': 0,
    }
