# Copyright 2026 The Wazo Authors  (see the AUTHORS file)
# SPDX-License-Identifier: GPL-3.0-or-later

import unicodedata
from functools import partial
from typing import Any

from unidecode import unidecode

from ..plugin import _confd_folded


def make_user(
    user_id: int, firstname: str, lastname: str | None, exten: str
) -> dict[str, Any]:
    return {
        'id': user_id,
        'uuid': f'00000000-0000-0000-0000-{user_id:012d}',
        'agent_id': None,
        'line_id': 100 + user_id,
        'firstname': firstname,
        'lastname': lastname,
        'exten': exten,
        'email': None,
        'mobile_phone_number': None,
        'voicemail_number': None,
        'userfield': None,
        'description': None,
    }


# the requests that load the snapshot: pages of the users, in a stable order
LOAD_PARAMS = {'view': 'directory', 'order': 'id'}


def _collated_key(column: str, user: dict[str, Any]) -> tuple[bool, str]:
    text = '' if user[column] is None else str(user[column])
    if column in ('firstname', 'lastname'):
        text = text.casefold()
    return (text == '', unicodedata.normalize('NFKD', text))


def is_load(params: dict[str, Any]) -> bool:
    return LOAD_PARAMS.items() <= params.items() and 'search' not in params


class FakeConfd:
    """GET /users like confd: filters, SQL order by lastname, then a collated sort.

    `snapshot_failure` acts on the load of the snapshot only; `failure` acts on
    every request.
    """

    def __init__(self, users: list[dict[str, Any]]) -> None:
        self.users = list(users)
        self.calls: list[dict[str, Any]] = []
        self.failure: Exception | None = None
        self.snapshot_failure: Exception | None = None

    def infos(self) -> dict[str, str]:
        return {'uuid': 'my-wazo-uuid'}

    def users_list(self, **params: Any) -> dict[str, Any]:
        self.calls.append(params)
        if self.failure is not None:
            raise self.failure
        if is_load(params) and self.snapshot_failure is not None:
            raise self.snapshot_failure

        rows = list(self.users)
        if params.get('search'):
            needle = unidecode(params['search']).lower()
            rows = [
                u for u in rows if any(needle in value for value in _confd_folded(u))
            ]
        if isinstance(params.get('uuid'), str):
            wanted = params['uuid'].split(',')
            rows = [u for u in rows if u['uuid'] in wanted]
        for column in ('firstname', 'lastname'):
            if params.get(column):
                rows = [u for u in rows if u[column] == params[column]]

        # SQL: ORDER BY NULLIF(lastname, ''), so a user without one comes last
        rows.sort(key=partial(_collated_key, 'lastname'))
        reverse = params.get('direction') == 'desc'
        # then Python, only for an `order`: a stable sort, so ties keep the SQL order
        if order := params.get('order'):
            rows.sort(key=partial(_collated_key, order), reverse=reverse)
        offset, limit = params.get('offset', 0), params.get('limit')
        page = rows[offset:] if not limit else rows[offset : offset + limit]
        return {'items': page, 'total': len(rows)}

    def snapshot_loads(self) -> list[dict[str, Any]]:
        return [call for call in self.calls if is_load(call)]

    def listings(self) -> list[dict[str, Any]]:
        return [call for call in self.calls if not is_load(call)]

    def searched(self) -> list[dict[str, Any]]:
        return [call for call in self.calls if 'search' in call]
