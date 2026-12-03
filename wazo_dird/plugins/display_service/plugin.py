# Copyright 2019-2026 The Wazo Authors  (see the AUTHORS file)
# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

import logging
from typing import Any

from wazo_dird import BaseServicePlugin, database
from wazo_dird.database.helpers import Session
from wazo_dird.plugin_manager import ServiceDependencies
from wazo_dird.plugins.profile_service.cache import ProfileCache, shared_profile_cache

logger = logging.getLogger(__name__)


class DisplayServicePlugin(BaseServicePlugin):
    def load(self, dependencies: ServiceDependencies) -> _DisplayService:
        return _DisplayService(
            database.DisplayCRUD(Session),
            shared_profile_cache(dependencies['config']),
        )


class _DisplayService:
    def __init__(
        self, crud: database.DisplayCRUD, profile_cache: ProfileCache | None
    ) -> None:
        self._display_crud = crud
        # A profile holds its display's columns: a display write empties it
        self._profile_cache = profile_cache

    def count(self, visible_tenants: list[str] | None, **list_params: Any) -> int:
        return self._display_crud.count(visible_tenants, **list_params)

    def create(self, **body: Any) -> dict[str, Any]:
        display = self._display_crud.create(**body)
        self._clear_profile_cache()
        return display

    def delete(self, display_uuid: str, visible_tenants: list[str] | None) -> None:
        self._display_crud.delete(visible_tenants, display_uuid)
        self._clear_profile_cache()

    def edit(
        self, display_uuid: str, visible_tenants: list[str] | None, **body: Any
    ) -> None:
        self._display_crud.edit(visible_tenants, display_uuid, **body)
        self._clear_profile_cache()

    def _clear_profile_cache(self) -> None:
        if self._profile_cache is not None:
            self._profile_cache.clear()

    def get(
        self, display_uuid: str, visible_tenants: list[str] | None
    ) -> dict[str, Any]:
        return self._display_crud.get(visible_tenants, display_uuid)

    def list_(
        self, visible_tenants: list[str] | None, **list_params: Any
    ) -> list[dict[str, Any]]:
        return self._display_crud.list_(visible_tenants, **list_params)
