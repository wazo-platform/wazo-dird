# Copyright 2026 The Wazo Authors  (see the AUTHORS file)
# SPDX-License-Identifier: GPL-3.0-or-later

import unittest
from typing import Any
from unittest.mock import Mock, patch

from flask import Flask
from hamcrest import assert_that, calling, raises
from marshmallow import ValidationError

from ..http import WazoContactList

SOURCE_UUID = '3f7f5e5a-4a0d-4e0f-9d3e-0d0b0a0c0e01'
VISIBLE_TENANTS = ['tenant-1', 'tenant-2']
CONFD_USER = {
    'id': 1,
    'uuid': '7ca42f43-8bd9-4a26-acb8-cb756f42bebb',
    'line_id': 2,
    'agent_id': None,
    'firstname': 'John',
    'lastname': 'Doe',
    'email': 'john@doe.com',
    'exten': '1234',
    'mobile_phone_number': None,
    'voicemail_number': None,
    'userfield': None,
    'description': None,
    'context': 'default',
}


class TestWazoContactList(unittest.TestCase):
    def setUp(self) -> None:
        self.plugin = Mock()
        self.plugin.list_contacts.return_value = {'total': 12, 'items': [CONFD_USER]}
        self.source_service = Mock()
        self.source_service.get_plugin.return_value = self.plugin
        patcher = patch(
            'wazo_dird.plugins.wazo_user_backend.http.get_tenant_uuids',
            return_value=VISIBLE_TENANTS,
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.resource = WazoContactList(self.source_service)

    def get(self, query: str = '') -> Any:
        with Flask(__name__).test_request_context(f'/?{query}'):
            return self.resource.get(SOURCE_UUID)

    def test_the_query_string_gives_the_list_parameters(self) -> None:
        defaults: dict[str, Any] = {
            'search': None,
            'recurse': False,
            'order': None,
            'direction': 'asc',
            'offset': 0,
            'limit': None,
            'order_insensitive': False,
        }
        queries: dict[str, dict[str, Any]] = {
            'limit=5&offset=2&order=lastname&direction=desc': {
                'order': 'lastname',
                'direction': 'desc',
                'offset': 2,
                'limit': 5,
            },
            # what the mobile app sends
            'offset=0&order=firstname': {'order': 'firstname'},
        }
        for query, expected in queries.items():
            with self.subTest(query=query):
                self.plugin.list_contacts.reset_mock()

                self.get(query)

                self.plugin.list_contacts.assert_called_once_with(
                    **{**defaults, **expected}
                )

    def test_an_order_that_is_not_a_sort_column_is_refused_before_the_source(
        self,
    ) -> None:
        # the plugin sorts on these two columns only: the schema is what guards it
        for order in ('id', 'exten', 'unknown'):
            with self.subTest(order=order):
                assert_that(
                    calling(self.get).with_args(f'order={order}'),
                    raises(ValidationError),
                )

        self.source_service.get_plugin.assert_not_called()
