# Copyright 2014-2026 The Wazo Authors  (see the AUTHORS file)
# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

import logging
import math
from collections.abc import Callable, Iterable, Iterator, Mapping
from time import monotonic
from typing import Any, TypeVar, cast

from requests.exceptions import RequestException
from unidecode import unidecode
from wazo_confd_client import Client as ConfdClient

from wazo_dird import BaseSourcePlugin, make_result_class
from wazo_dird.config import _DEFAULT_CONFIG
from wazo_dird.exception import SourceUnavailable, WazoConfdError
from wazo_dird.helpers import BackendViewDependencies, BaseBackendView
from wazo_dird.plugin_helpers.confd_client_registry import registry
from wazo_dird.plugins.base_plugins import LookupArgs, SourcePluginDependencies
from wazo_dird.plugins.source_result import _SourceResult as SourceResult
from wazo_dird.utils import is_uuid

from . import http
from .cache import RefreshingSnapshot, shared_refresh_executor, stop_refresh_executor
from .schemas import FIRST_MATCHED_COLUMNS
from .user_snapshot import User, UserSnapshot, is_plain_listing, sql_order_key

logger = logging.getLogger(__name__)

# confd documents maxItems 20 on the `uuid` filter of GET /users
LIST_BATCH_SIZE = 20


# the columns of confd's `search` filter that the directory view sends
CONFD_SEARCHED_COLUMNS = (
    'description',
    'userfield',
    'email',
    'mobile_phone_number',
    'exten',
)


def _confd_folded(user: User) -> tuple[str, ...]:
    # caller_id is not in the view: by default, it is the first and last name
    caller_id = ' '.join(name for name in (user['firstname'], user['lastname']) if name)
    values = (caller_id, *(user.get(column) for column in CONFD_SEARCHED_COLUMNS))
    return tuple(unidecode(str(value).lower()) for value in values if value)


N = TypeVar('N', int, float)


def _setting(
    settings: Mapping[str, Any],
    key: str,
    convert: Callable[[Any], N],
    minimum: float = -math.inf,
) -> N:
    defaults = cast('Mapping[str, Any]', _DEFAULT_CONFIG['wazo_user_backend'])
    default = convert(defaults[key])
    raw = settings.get(key, default)
    try:
        value = convert(raw)
    except (TypeError, ValueError):
        pass
    else:
        if value >= minimum:
            return value
    logger.warning(
        'wazo_user_backend.%s: invalid value %r, using %s', key, raw, default
    )
    return default


class WazoUserView(BaseBackendView):
    backend = 'wazo'
    list_resource = http.WazoList
    item_resource = http.WazoItem
    contact_list_resource = http.WazoContactList

    def load(self, dependencies: BackendViewDependencies) -> None:  # type: ignore[override]
        super().load(dependencies)
        api = dependencies['api']
        source_service = dependencies['services']['source']

        api.add_resource(
            self.contact_list_resource,
            "/backends/wazo/sources/<source_uuid>/contacts",
            resource_class_args=((source_service,)),
        )

    def unload(self) -> None:
        registry.unregister_all()


class WazoUserPlugin(BaseSourcePlugin):
    _valid_keys = [
        'id',
        'uuid',
        'exten',
        'firstname',
        'lastname',
        'userfield',
        'email',
        'description',
        'mobile_phone_number',
        'voicemail_number',
    ]

    _client: ConfdClient | None
    _searched_columns: list[str]
    _first_matched_columns: list[str]
    _SourceResult: type[SourceResult]
    _page_size: int

    def __init__(self) -> None:
        self._client = None
        self._uuid: str | None = None
        self._snapshot: RefreshingSnapshot[UserSnapshot] | None = None
        self._search_params: dict[str, Any] = {'view': 'directory'}

    def load(self, dependencies: SourcePluginDependencies) -> None:
        config = dependencies['config']
        self.name = config['name']
        self._searched_columns = config.get('searched_columns', [])
        self._first_matched_columns = self._supported_first_matched_columns(
            config.get('first_matched_columns', [])
        )
        self._client = registry.get(config)

        self._SourceResult = make_result_class(
            'wazo', self.name, 'uuid', format_columns=config.get('format_columns')
        )
        self._search_params.update(
            cast('dict[str, Any]', config.get('extra_search_params', {}))
        )
        settings = dependencies['main_config']['wazo_user_backend']
        ttl = _setting(settings, 'contacts_cache_ttl', float)
        if ttl > 0 and config.get('extra_search_params'):
            logger.warning('%s: extra_search_params disable the user cache', self.name)
        elif ttl > 0:
            self._page_size = _setting(settings, 'contacts_cache_page_size', int, 1)
            workers = _setting(settings, 'contacts_cache_load_workers', int, 1)
            self._snapshot = RefreshingSnapshot(
                self.name,
                self._load_snapshot,
                ttl,
                shared_refresh_executor(workers),
                max_age=_setting(settings, 'contacts_cache_max_age', float),
                errors=(RequestException, KeyError, ValueError),
                clock=monotonic,
            )
        logger.info('Wazo %s successfully loaded', config['name'])

    def unload(self) -> None:
        registry.unregister_all()
        stop_refresh_executor()

    def _current_snapshot(self, operation: str) -> UserSnapshot | None:
        if self._snapshot is None:
            return None
        read = self._snapshot.get()
        if read.stale:
            logger.info('%s: %s served from a stale snapshot', self.name, operation)
        return read.value

    def search(self, term: str, args: LookupArgs | None = None) -> list[SourceResult]:
        clean_term = unidecode(term.lower())
        limit = args['limit'] if args else None
        snapshot = self._current_snapshot('lookup')
        if snapshot is not None:
            return self._results(snapshot.search(clean_term)[:limit])
        entries = list(self._fetch_entries(term))

        def match_fn(entry: SourceResult) -> bool:
            clean_values = self._folded(entry)
            return any(clean_term in value for value in clean_values)

        matches = list(filter(match_fn, entries))
        logger.debug(
            'Fetched %d entries, %d match the term', len(entries), len(matches)
        )
        return matches[:limit]

    def _results(self, users: Iterable[User]) -> list[SourceResult]:
        # a snapshot exists, so its load already read the uuid
        uuid = self._get_wazo_uuid()
        return [self._source_result_from_entry(user, uuid) for user in users]

    def _folded(self, result: SourceResult) -> tuple[str, ...]:
        return tuple(
            unidecode(str(result.fields.get(column) or '').lower())
            for column in self._searched_columns
        )

    def _load_snapshot(self) -> UserSnapshot:
        uuid = self._get_wazo_uuid()
        users = self._load_users()

        def fold(user: User) -> tuple[str, ...]:
            return self._folded(self._source_result_from_entry(user, uuid))

        return UserSnapshot.build(users, fold, _confd_folded)

    def _load_users(self) -> list[User]:
        users, changed = self._read_pages()
        if changed:
            logger.info('%s: the users changed during the load, reloading', self.name)
            users, _ = self._read_pages()
        return users

    def _read_pages(self) -> tuple[list[User], bool]:
        """The users, and whether their number changed between the pages.

        `order=id` sorts the id as text, so a user created or deleted during the
        load can shift any page: one user is then read twice, or not at all.
        """
        assert self._client is not None
        users: dict[str, User] = {}
        offset, total = 0, None
        totals: set[int] = set()
        while total is None or offset < total:
            page = self._client.users.list(
                view='directory',
                order='id',
                limit=self._page_size,
                offset=offset,
            )
            total = page['total']
            totals.add(total)
            # confd gives a row per extension of the main line; only the row of
            # the main extension has an exten
            for user in page['items']:
                known = users.get(user['uuid'])
                if known is None or user.get('exten') or not known.get('exten'):
                    users[user['uuid']] = user
            if not page['items']:
                break
            offset += len(page['items'])
        return list(users.values()), len(totals) > 1

    def list_contacts(self, **params: Any) -> dict[str, Any]:
        """The users confd lists for `params`, from the snapshot when it can."""
        plain = is_plain_listing(params)
        snapshot = self._current_snapshot('listing') if plain else None
        if snapshot is None:
            return self._list_confd(**params)
        return snapshot.listing(params)

    def _list_confd(self, **params: Any) -> dict[str, Any]:
        assert self._client is not None
        try:
            users: dict[str, Any] = self._client.users.list(view='directory', **params)
        # a malformed answer (not JSON, a bad error body) is a confd failure too
        except (RequestException, TypeError, ValueError) as e:
            logger.error('%s: cannot list the users: %s', self.name, e)
            raise WazoConfdError(self._client, e)
        return users

    def first_match(
        self, term: str, args: dict[str, Any] | None = None
    ) -> SourceResult | None:
        logger.debug('Looking for "%s"', term)

        for column in self._first_matched_columns:
            match_ = self._fetch_exact_matches(column, [term]).get(term)
            if match_ is not None:
                logger.debug('Found a match for "%s" on column %s', term, column)
                return match_

        logger.debug('Found no match')
        return None

    def _supported_first_matched_columns(self, columns: list[str]) -> list[str]:
        unsupported = [
            column for column in columns if column not in FIRST_MATCHED_COLUMNS
        ]
        if unsupported:
            logger.warning(
                '%s: confd cannot match %s exactly, ignored; expected any of %s',
                self.name,
                unsupported,
                FIRST_MATCHED_COLUMNS,
            )
        return [column for column in columns if column in FIRST_MATCHED_COLUMNS]

    def _fetch_exact_matches(
        self, column: str, terms: list[str]
    ) -> dict[str, SourceResult]:
        # confd ignores an empty filter and returns every user
        wanted = [term for term in terms if term]
        if not wanted:
            return {}

        logger.debug('Looking for "%s"="%s"', column, wanted)
        entries = self._fetch_entries(','.join(wanted), column)
        matches: dict[str, SourceResult] = {}
        for entry in entries:
            value = entry.fields.get(column)
            if value is not None and value in wanted:
                matches.setdefault(value, entry)
        return matches

    def match_all(
        self, terms: list[str], args: dict[str, Any] | None = None
    ) -> dict[str, SourceResult]:
        results: dict[str, SourceResult] = {}

        for column in self._first_matched_columns:
            for value, entry in self._fetch_exact_matches(column, terms).items():
                results.setdefault(value, entry)

        if not results:
            logger.debug('Found no match')
        return results

    def canonical_unique_id(self, unique_id: str) -> str | None:
        if not self._is_known_id_form(unique_id):
            return None

        user = self._confd_user(unique_id)
        return user['uuid'] if user else None

    def translate_unique_id(self, unique_id: str) -> str:
        # --- transition: drop this resolution once every favorite is
        # migrated; any id is then deleted as given ---
        if not unique_id.isdigit():
            return unique_id
        user = self._confd_user(unique_id)
        return user['uuid'] if user else unique_id

    def _confd_user(self, unique_id: str) -> dict[str, Any] | None:
        """The confd user an id names, `None` if confd knows none.

        confd resolves `GET /users/<id_or_uuid>`, so this both proves the
        contact exists and gives the uuid the favorite is stored under.
        """
        assert self._client is not None
        try:
            user: dict[str, Any] = self._client.users.get(unique_id)
        except RequestException as e:
            response = getattr(e, 'response', None)
            if getattr(response, 'status_code', None) == 404:
                logger.info('%s: confd knows no user %s', self.name, unique_id)
                return None
            logger.error('%s: confd request failed: %s', self.name, e)
            raise SourceUnavailable(self.name)

        return user

    def _is_known_id_form(self, unique_id: str) -> bool:
        """Reject an id of the wrong shape before asking confd about it.

        confd resolves `GET /users/<id_or_uuid>`, so the shape has to be
        checked here: without it a confd id would stay acceptable after the
        transition ends.
        """
        # --- transition: drop `or unique_id.isdigit()` once every favorite is
        # migrated; a client still sending a confd id then gets a 400 ---
        return is_uuid(unique_id) or unique_id.isdigit()

    def list(
        self, unique_ids: list[str], args: dict[str, Any] | None = None
    ) -> list[SourceResult]:
        """List contacts by unique id (user uuid)

        With a snapshot, the answer comes from it alone: a uuid it does not know
        (a user created since its load, or deleted) is not listed, and confd is
        not asked. Without one, confd is asked, in batches.
        """
        if (snapshot := self._current_snapshot('favorites')) is not None:
            return self._results(snapshot.by_uuids(unique_ids))
        results: list[SourceResult] = []
        for start in range(0, len(unique_ids), LIST_BATCH_SIZE):
            batch = unique_ids[start : start + LIST_BATCH_SIZE]
            results.extend(self._fetch_entries(','.join(batch), 'uuid'))
        # the order of one confd request, whatever the batches
        results.sort(key=lambda result: sql_order_key(result.fields))
        return results

    def _fetch_entries(
        self, term: str | None = None, column: str = 'search'
    ) -> Iterable[SourceResult]:
        try:
            uuid = self._get_wazo_uuid()
            entries = self._fetch_users(term, column)
        except RequestException as e:
            # a lookup or favorites fan out to many sources: answer the others
            logger.error('%s: confd request failed, no result: %s', self.name, e)
            return []

        return (self._source_result_from_entry(entry, uuid) for entry in entries)

    def _get_wazo_uuid(self) -> str:
        if self._uuid:
            return self._uuid

        assert self._client is not None
        infos = self._client.infos()
        uuid: str = infos['uuid']
        self._uuid = uuid
        return uuid

    def _fetch_users(
        self, term: str | None = None, column: str = 'search'
    ) -> Iterator[dict[str, Any]]:
        search_params = dict(self._search_params)
        if term:
            search_params[column] = term
        assert self._client is not None
        users = self._client.users.list(**search_params)
        logger.debug('Fetched %s users', users['total'])
        return (user for user in users['items'])

    def _source_result_from_entry(
        self, entry: dict[str, Any], uuid: str
    ) -> SourceResult:
        fields = {key: entry.get(key) for key in self._valid_keys}
        firstname = fields['firstname'] or ''
        lastname = fields['lastname'] or ''
        fullname = ' '.join(fragment for fragment in (firstname, lastname) if fragment)
        fields['full_name'] = fullname
        return self._SourceResult(
            fields,
            xivo_id=uuid,
            agent_id=entry['agent_id'],
            user_id=entry['id'],
            user_uuid=entry['uuid'],
            endpoint_id=entry['line_id'],
        )
