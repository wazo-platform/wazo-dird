# Copyright 2026 The Wazo Authors  (see the AUTHORS file)
# SPDX-License-Identifier: GPL-3.0-or-later

import unittest
from typing import Any, cast
from unittest.mock import Mock, patch

from wazo_dird.config import _DEFAULT_CONFIG
from wazo_dird.plugins.base_plugins import SourcePluginDependencies

from ..cache import Executor
from ..plugin import WazoUserPlugin
from .confd_fake import FakeConfd
from .executors import ManualExecutor

SOURCE_CONFIG = {
    'uuid': 'ae086548-2d36-4367-8914-8dfcd8645ca7',
    'backend': 'wazo',
    'tenant_uuid': '02153e33-4b59-4a9f-8cd1-7e917b306e1d',
    'confd': {},
    'auth': {},
    'name': 'my_test_xivo',
    'searched_columns': ['firstname', 'lastname', 'full_name'],
}


class SnapshotPluginTestCase(unittest.TestCase):
    """A `wazo` source on a fake confd, with a clock and a load executor to drive."""

    users: list[dict[str, Any]]

    def setUp(self) -> None:
        self.confd = FakeConfd(self.users)
        self.client = Mock(host='confd', port=9486, timeout=10)
        self.client.users.list.side_effect = self.confd.users_list
        self.client.infos.side_effect = self.confd.infos
        self.now = 1000.0
        patcher = patch(
            'wazo_dird.plugins.wazo_user_backend.plugin.monotonic', lambda: self.now
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.executor = ManualExecutor()
        executor_patcher = patch(
            'wazo_dird.plugins.wazo_user_backend.plugin.shared_refresh_executor',
            self.current_executor,
        )
        executor_patcher.start()
        self.addCleanup(executor_patcher.stop)

    def current_executor(self, workers: int) -> Executor:
        return self.executor

    def make_plugin(
        self,
        main_config: dict[str, Any] | None = None,
        *,
        ttl: float | None = None,
        **config: Any,
    ) -> WazoUserPlugin:
        settings = {
            **_DEFAULT_CONFIG['wazo_user_backend'],
            **(main_config or {}).get('wazo_user_backend', {}),
        }
        if ttl is not None:
            settings['contacts_cache_ttl'] = ttl
        dependencies = {
            'config': {**SOURCE_CONFIG, **config},
            'main_config': {'wazo_user_backend': settings},
            'auth_client': Mock(),
            'token_renewer': Mock(),
        }
        plugin = WazoUserPlugin()
        with patch('wazo_dird.plugins.wazo_user_backend.plugin.registry') as registry:
            registry.get.return_value = self.client
            plugin.load(cast(SourcePluginDependencies, dependencies))
        return plugin

    def make_loaded_plugin(self, *args: Any, **kwargs: Any) -> WazoUserPlugin:
        """A plugin that answers from its snapshot."""
        plugin = self.make_plugin(*args, **kwargs)
        self.reload(plugin)
        return plugin

    def reload(self, plugin: WazoUserPlugin) -> None:
        """A request starts the load that is due, then the load pool runs it."""
        plugin.search('')
        self.executor.run_all()
