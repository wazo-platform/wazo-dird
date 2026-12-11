# Copyright 2026 The Wazo Authors  (see the AUTHORS file)
# SPDX-License-Identifier: GPL-3.0-or-later

import unittest
from unittest.mock import Mock

from hamcrest import assert_that, calling, is_, raises

from wazo_dird.exception import NoSuchSource

from ..plugin import _SourceService

SOURCE_UUID = '3f7f5e5a-4a0d-4e0f-9d3e-0d0b0a0c0e01'
VISIBLE_TENANTS = ['tenant-1', 'tenant-2']


class TestGetPlugin(unittest.TestCase):
    def setUp(self) -> None:
        self.crud = Mock()
        self.source_manager = Mock()
        self.plugin = self.source_manager.get.return_value
        self.service = _SourceService(self.crud, self.source_manager)

    def test_the_plugin_of_a_visible_source_of_the_backend(self) -> None:
        plugin = self.service.get_plugin('wazo', SOURCE_UUID, VISIBLE_TENANTS)

        assert_that(plugin, is_(self.plugin))
        self.crud.get.assert_called_once_with('wazo', SOURCE_UUID, VISIBLE_TENANTS)
        self.source_manager.get.assert_called_once_with(SOURCE_UUID)

    def test_a_source_of_another_tenant_or_backend_is_not_loaded(self) -> None:
        self.crud.get.side_effect = NoSuchSource(SOURCE_UUID)

        assert_that(
            calling(self.service.get_plugin).with_args(
                'wazo', SOURCE_UUID, VISIBLE_TENANTS
            ),
            raises(NoSuchSource),
        )
        self.source_manager.get.assert_not_called()

    def test_a_source_deleted_after_the_check_is_unknown(self) -> None:
        self.source_manager.get.return_value = None

        assert_that(
            calling(self.service.get_plugin).with_args(
                'wazo', SOURCE_UUID, VISIBLE_TENANTS
            ),
            raises(NoSuchSource),
        )
