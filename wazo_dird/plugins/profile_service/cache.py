# Copyright 2026 The Wazo Authors  (see the AUTHORS file)
# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

import copy
import logging
import threading
import time
from collections.abc import Callable, Mapping
from typing import Any

logger = logging.getLogger(__name__)

Profile = dict[str, Any]


class ProfileCache:
    """Profiles by tenant and name, kept `ttl` seconds or until `clear`

    Any profile, source, display or phonebook write empties it; each caller
    gets a copy.
    """

    def __init__(self, ttl: int, clock: Callable[[], float] = time.monotonic) -> None:
        self.ttl = ttl
        self._clock = clock
        self._lock = threading.Lock()
        self._entries: dict[tuple[str, str], tuple[float, Profile]] = {}
        # Moved by every clear: a load started before a clear is not stored
        self._generation = 0

    def get_or_load(
        self, tenant_uuid: str, name: str, loader: Callable[[], Profile]
    ) -> Profile:
        key = (tenant_uuid, name)
        with self._lock:
            entry = self._entries.get(key)
            if entry is not None and entry[0] > self._clock():
                return copy.deepcopy(entry[1])
            generation = self._generation

        # The database is read outside the lock, so readers never wait on it
        profile = loader()

        with self._lock:
            if self._generation == generation:
                self._entries[key] = (self._clock() + self.ttl, profile)
            else:
                logger.debug(
                    'Profile %s of tenant %s changed while loading: not cached',
                    name,
                    tenant_uuid,
                )
        return copy.deepcopy(profile)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
            self._generation += 1


_shared_cache: ProfileCache | None = None
_shared_cache_lock = threading.Lock()


def shared_profile_cache(main_config: Mapping[str, Any]) -> ProfileCache | None:
    """The cache of the profile, source and display services; None if disabled"""
    global _shared_cache
    ttl = main_config['profile_service']['cache_ttl']
    if ttl == 0:
        return None
    with _shared_cache_lock:
        if _shared_cache is None:
            _shared_cache = ProfileCache(ttl)
        return _shared_cache
