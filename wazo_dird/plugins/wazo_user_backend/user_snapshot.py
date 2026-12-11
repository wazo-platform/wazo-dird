# Copyright 2026 The Wazo Authors  (see the AUTHORS file)
# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

import unicodedata
from collections.abc import Callable, Iterable
from typing import Any, NamedTuple

User = dict[str, Any]

# the keys of a listing that the snapshot reproduces: a `uuid` filter, a sort, a page
_LISTING_KEYS = set(
    'order direction offset limit uuid search recurse order_insensitive'.split()
)


def collation_key(value: Any) -> tuple[bool, str]:
    """How confd sorts a name: case-folded, NFKD-normalized, empty ones last."""
    text = '' if value is None else str(value).casefold()
    return (text == '', unicodedata.normalize('NFKD', text))


def sql_order_key(user: User) -> tuple[bool, str]:
    """How confd's SQL step orders users: by NULLIF(lastname, ''), empty ones last."""
    return collation_key(user['lastname'])


def is_plain_listing(params: dict[str, Any]) -> bool:
    # the schema of the listing always gives an `order`, one of two columns that
    # confd sorts without case, as `collation_key` does
    return (
        params.keys() <= _LISTING_KEYS
        and not any(params.get(k) for k in ('search', 'recurse'))
        and params.get('limit') != 0
    )


class UserSnapshot(NamedTuple):
    """The confd users of a source, in confd's lookup order. Immutable.

    `folded` holds the searched columns of each user, and `confd_folded` the
    columns confd searches, without case nor accents. `position` gives the
    index of each uuid in `users`.
    """

    users: tuple[User, ...]
    folded: tuple[tuple[str, ...], ...]
    confd_folded: tuple[tuple[str, ...], ...]
    position: dict[str, int]

    @classmethod
    def build(
        cls,
        users: Iterable[User],
        fold: Callable[[User], tuple[str, ...]],
        confd_fold: Callable[[User], tuple[str, ...]],
    ) -> UserSnapshot:
        # a lookup has no `order`: confd answers in the order of its SQL step
        ordered = tuple(sorted(users, key=sql_order_key))
        return cls(
            ordered,
            tuple(fold(user) for user in ordered),
            tuple(confd_fold(user) for user in ordered),
            {user['uuid']: i for i, user in enumerate(ordered)},
        )

    def search(self, folded_term: str) -> list[User]:
        """The users confd finds for the term, then the source's columns match."""
        return [
            user
            for user, folded, confd in zip(self.users, self.folded, self.confd_folded)
            if any(folded_term in value for value in confd)
            and any(folded_term in value for value in folded)
        ]

    def by_uuids(self, uuids: Iterable[str]) -> list[User]:
        """The users found, in snapshot order."""
        found = {i for uuid in uuids if (i := self.position.get(uuid)) is not None}
        return [self.users[i] for i in sorted(found)]

    def listing(self, params: dict[str, Any]) -> dict[str, Any]:
        """What confd answers to a plain listing (see `is_plain_listing`)."""
        uuid = params.get('uuid')
        # confd splits `uuid` on commas and matches each one exactly, before sorting
        users = list(self.users) if uuid is None else self.by_uuids(uuid.split(','))
        # the users are in the SQL order; a stable sort keeps it for ties
        order = params['order']
        reverse = params.get('direction') == 'desc'
        users.sort(key=lambda u: collation_key(u[order]), reverse=reverse)
        offset, limit = params.get('offset', 0), params.get('limit')
        page = users[offset : offset + limit if limit else None]
        return {'total': len(users), 'items': page}
