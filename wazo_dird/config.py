# Copyright 2014-2026 The Wazo Authors  (see the AUTHORS file)
# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

import argparse
from collections.abc import Sequence
from typing import Any, Literal, TypedDict

from xivo.chain_map import ChainMap
from xivo.config_helper import parse_config_file, read_config_file_hierarchy
from xivo.xivo_logging import get_log_level_by_name


class AuthConfig(TypedDict, total=False):
    host: str
    port: int
    prefix: str | None
    https: bool
    key_file: str
    username: str
    password: str
    master_tenant_uuid: str


class ConfdConfig(TypedDict, total=False):
    host: str
    port: int
    prefix: str | None
    https: bool


class EnabledPluginsConfig(TypedDict):
    backends: dict[str, bool]
    services: dict[str, bool]
    views: dict[str, bool]


class ServiceDiscoveryConfig(TypedDict):
    enabled: bool
    advertise_address: Literal['auto'] | str
    advertise_port: int
    advertise_address_interface: str
    refresh_interval: int
    retry_interval: int
    ttl_interval: int
    extra_tags: list[str]


class CORSConfig(TypedDict):
    enabled: bool
    allow_headers: list[str]


class RestAPIConfig(TypedDict):
    listen: str
    port: int
    certificate: None  # Deprecated
    private_key: None  # Deprecated
    cors: CORSConfig
    min_threads: int
    max_threads: int
    # resource cache_control_key -> Cache-Control max-age, in seconds
    cache_control: dict[str, int | None]


class BusConfig(TypedDict):
    enabled: bool
    username: str
    password: str
    host: str
    port: int
    exchange_name: str
    exchange_type: str


Scheme = Literal['http', 'https']


class ConsulConfig(TypedDict):
    scheme: Scheme
    port: int


class ReverseServiceConfig(TypedDict, total=False):
    executor_workers: int | None


class LookupServiceConfig(TypedDict, total=False):
    executor_workers: int | None


class FavoritesServiceConfig(TypedDict, total=False):
    executor_workers: int | None


class GoogleBackendConfig(TypedDict, total=False):
    contacts_cache_ttl: int


class WazoUserBackendConfig(TypedDict, total=False):
    contacts_cache_ttl: float
    contacts_cache_max_age: float
    contacts_cache_page_size: int
    contacts_cache_load_workers: int


class Config(TypedDict, total=False):
    uuid: str
    auth: AuthConfig
    confd: ConfdConfig
    config_file: str
    db_uri: str
    debug: bool
    extra_config_files: str
    enabled_plugins: EnabledPluginsConfig
    log_level: str
    log_filename: str
    rest_api: RestAPIConfig
    services: dict[str, dict[str, Any]]
    reverse_service: ReverseServiceConfig
    lookup_service: LookupServiceConfig
    favorites_service: FavoritesServiceConfig
    google_backend: GoogleBackendConfig
    wazo_user_backend: WazoUserBackendConfig
    user: str
    bus: BusConfig
    consul: ConsulConfig
    service_discovery: ServiceDiscoveryConfig


_DEFAULT_HTTPS_PORT = 9489
_DEFAULT_CONFIG: Config = {
    'auth': {
        'host': 'localhost',
        'port': 80,
        'https': False,
        'key_file': '',
    },
    'confd': {
        'host': 'localhost',
        'port': 9486,
        'prefix': None,
        'https': False,
    },
    'config_file': '/etc/wazo-dird/config.yml',
    'db_uri': 'postgresql://asterisk:proformatique@localhost/asterisk?application_name=wazo-dird',
    'debug': False,
    'extra_config_files': '/etc/wazo-dird/conf.d/',
    'enabled_plugins': {
        'backends': {
            'conference': True,
            'csv': True,
            'csv_ws': True,
            'google': True,
            'ldap': True,
            'office365': True,
            'personal': True,
            'phonebook': True,
            'wazo': True,
        },
        'services': {
            'cleanup': True,
            'config': True,
            'display': True,
            'favorites': True,
            'lookup': True,
            'personal': True,
            'phonebook': True,
            'profile': True,
            'reverse': True,
            'source': True,
        },
        'views': {
            'api_view': True,
            'backends_view': True,
            'conference_view': True,
            'config_view': True,
            'csv_backend': True,
            'csv_ws_backend': True,
            'default_json': True,
            'displays_view': True,
            'google_view': True,
            'graphql_view': True,
            'headers_view': True,
            'ldap_backend': True,
            'metrics': False,
            'office365_backend': True,
            'personal_backend': True,
            'personal_view': True,
            'phonebook_backend': True,
            'phonebook_view': True,
            'phonebook_deprecated_view': True,
            'profile_sources_view': True,
            'profiles_view': True,
            'sources_view': True,
            'status_view': True,
            'wazo_backend': True,
        },
    },
    'log_level': 'info',
    'log_filename': '/var/log/wazo-dird.log',
    'rest_api': {
        'listen': '127.0.0.1',
        'port': _DEFAULT_HTTPS_PORT,
        'certificate': None,  # Deprecated
        'private_key': None,  # Deprecated
        'cors': {
            'enabled': True,
            'allow_headers': ['Content-Type', 'X-Auth-Token', 'Wazo-Tenant'],
        },
        'min_threads': 10,
        'max_threads': 100,
        'cache_control': {'profile_sources': 60},
    },
    'reverse_service': {
        'executor_workers': None,  # None: inherit rest_api.max_threads
    },
    'lookup_service': {
        'executor_workers': None,  # None: inherit rest_api.max_threads
    },
    'favorites_service': {
        'executor_workers': None,  # None: inherit rest_api.max_threads
    },
    'google_backend': {
        'contacts_cache_ttl': 300,
    },
    'wazo_user_backend': {
        'contacts_cache_ttl': 60,
        'contacts_cache_max_age': 600,
        'contacts_cache_page_size': 5000,
        'contacts_cache_load_workers': 2,
    },
    'services': {
        'service_discovery': {
            'template_path': '/etc/wazo-dird/templates.d/',
            'services': {},
        }
    },
    'user': 'www-data',
    'bus': {
        'enabled': True,
        'username': 'guest',
        'password': 'guest',
        'host': 'localhost',
        'port': 5672,
        'exchange_name': 'wazo-headers',
        'exchange_type': 'headers',
    },
    'consul': {
        'scheme': 'http',
        'port': 8500,
    },
    'service_discovery': {
        'enabled': False,
        'advertise_address': 'auto',
        'advertise_port': _DEFAULT_HTTPS_PORT,
        'advertise_address_interface': 'eth0',
        'refresh_interval': 27,
        'retry_interval': 2,
        'ttl_interval': 30,
        'extra_tags': [],
    },
}


def load(argv: Sequence[str]) -> ChainMap:
    cli_config = _parse_cli_args(argv)
    file_config = read_config_file_hierarchy(ChainMap(cli_config, _DEFAULT_CONFIG))
    reinterpreted_config = _get_reinterpreted_raw_values(
        ChainMap(cli_config, file_config, _DEFAULT_CONFIG)
    )
    key_file = _load_key_file(ChainMap(cli_config, file_config, _DEFAULT_CONFIG))

    return ChainMap(
        reinterpreted_config, key_file, cli_config, file_config, _DEFAULT_CONFIG
    )


def _parse_cli_args(argv: Sequence[str]) -> dict[str, Any]:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        '-c',
        '--config-file',
        action='store',
        help="The path where is the config file. Default: %(default)s",
    )
    parser.add_argument(
        '-d',
        '--debug',
        action='store_true',
        help="Log debug messages. Overrides log_level. Default: %(default)s",
    )
    parser.add_argument(
        '-l',
        '--log-level',
        action='store',
        help="Logs messages with LOG_LEVEL details. Must be one of:\n"
        "critical, error, warning, info, debug. Default: %(default)s",
    )
    parser.add_argument(
        '-u', '--user', action='store', help="The owner of the process."
    )
    parsed_args = parser.parse_args(argv)

    result: dict[str, Any] = {}
    if parsed_args.config_file:
        result['config_file'] = parsed_args.config_file
    if parsed_args.debug:
        result['debug'] = parsed_args.debug
    if parsed_args.log_level:
        result['log_level'] = parsed_args.log_level
    if parsed_args.user:
        result['user'] = parsed_args.user

    return result


def _load_key_file(config: ChainMap) -> dict[str, Any]:
    filename = config.get('auth', {}).get('key_file')
    if not filename:
        return {}

    key_file = parse_config_file(filename)
    if not key_file:
        return {}

    return {
        'auth': {
            'username': key_file['service_id'],
            'password': key_file['service_key'],
        }
    }


def _get_reinterpreted_raw_values(config: ChainMap) -> dict[str, Any]:
    result: dict[str, Any] = {}

    log_level = config.get('log_level')
    if log_level:
        result['log_level'] = get_log_level_by_name(log_level)

    return result
