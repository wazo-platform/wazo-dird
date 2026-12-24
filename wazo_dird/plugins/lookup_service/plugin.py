# Copyright 2014-2026 The Wazo Authors  (see the AUTHORS file)
# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

import logging
from concurrent.futures import ALL_COMPLETED, Future, ThreadPoolExecutor, wait
from time import perf_counter
from typing import Any

from wazo_dird import BaseServicePlugin, BaseSourcePlugin, helpers
from wazo_dird.helpers import ProfileConfig
from wazo_dird.plugin_manager import ServiceDependencies
from wazo_dird.plugins.base_plugins import LookupArgs
from wazo_dird.plugins.source_result import _SourceResult as SourceResult

logger = logging.getLogger(__name__)
timing_logger = logger.getChild('timing')

# clients read only the first results; the API has no limit parameter yet
DEFAULT_LOOKUP_LIMIT = 50


class LookupServicePlugin(BaseServicePlugin):
    def __init__(self) -> None:
        self._service: _LookupService | None = None

    def load(self, dependencies: ServiceDependencies) -> _LookupService:
        try:
            self._service = _LookupService(
                dependencies['config'],
                dependencies['source_manager'],
                dependencies['controller'],
            )
            return self._service
        except KeyError:
            msg = (
                '%s should be loaded with "config" and "source_manager" but received: %s'
                % (self.__class__.__name__, ','.join(dependencies.keys()))
            )
            raise ValueError(msg)

    def unload(self) -> None:
        if self._service:
            self._service.stop()
            self._service = None


class _LookupService(helpers.BaseService):
    _service_name = 'lookup'

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        http_threads = self._config.get('rest_api', {}).get('max_threads', 10)
        executor_workers = self._config.get('lookup_service', {}).get(
            'executor_workers'
        )
        max_workers = executor_workers if executor_workers is not None else http_threads
        logger.info('Creating Lookup service threadpool [max_workers=%d]', max_workers)
        self._executor = ThreadPoolExecutor(max_workers=max_workers)

    def stop(self) -> None:
        self._executor.shutdown()

    def _async_search(
        self, source: BaseSourcePlugin, term: str, args: LookupArgs
    ) -> Future[helpers.TimedResult[list[SourceResult]]]:
        raise_stopper: helpers.RaiseStopper[list[SourceResult]] = helpers.RaiseStopper(
            return_on_raise=[]
        )
        submitted_at = perf_counter()
        future = self._executor.submit(
            helpers.timed,
            submitted_at,
            raise_stopper.execute,
            source.search,
            term,
            args,
        )
        setattr(future, 'name', source.name)
        return future

    def lookup(
        self,
        profile_config: ProfileConfig,
        tenant_uuid: str,
        term: str,
        user_uuid: str | None,
        token: str | None = None,
    ) -> list[SourceResult]:
        args = LookupArgs(
            token=token,
            user_uuid=user_uuid,
            xivo_user_uuid=user_uuid,
            limit=DEFAULT_LOOKUP_LIMIT,
        )
        futures = [
            self._async_search(source, term, args)
            for source in self.source_from_profile(profile_config)
        ]

        params: dict[str, Any] = {'return_when': ALL_COMPLETED}
        service_config = self.get_service_config(profile_config)
        timeout = (service_config.get('options') or {}).get('timeout')
        if timeout:
            params['timeout'] = timeout

        done, not_done = wait(futures, **params)
        results = []
        backend_stats: list[helpers.BackendStat] = []
        # in the profile order, so that the cut is the same for the same request
        for future in (f for f in futures if f in done):
            contacts, timing = future.result()
            backend_stats.append(
                helpers.BackendStat.finished(
                    getattr(future, 'name'), len(contacts), timing
                )
            )
            results.extend(contacts)
        backend_stats.extend(helpers.BackendStat.from_future(f) for f in not_done)
        helpers.log_backend_stats(timing_logger, 'lookup', backend_stats)
        return results[:DEFAULT_LOOKUP_LIMIT]
