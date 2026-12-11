#!/usr/bin/env python3
# Copyright 2026 The Wazo Authors  (see the AUTHORS file)
# SPDX-License-Identifier: GPL-3.0-or-later

"""A confd for the user snapshot tests: `GET /1.1/users` sorts and pages as confd.

The other confd assets ignore `limit` and `offset`. The sort follows xivo-dao
`search_collated`: SQL order by lastname, then a collated sort when the request
has an `order`.

    PUT /_state   {"users": [...], "load_delay": seconds, "fail": bool}
    GET /_stats   the user requests since the last state: counts, pages, queries
    GET /1.1/users/<uuid>

`load_delay` slows the snapshot load only. `fail` answers 503 to every user
list. The state survives a container restart. More than MAX_USERS_REQUESTS user
requests since the last state get a 503, to stop a runaway load.
"""

import json
import os
import threading
import time
import unicodedata
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

PORT = 9486
STATE_PATH = '/var/lib/snapshot-confd.json'
MAX_USERS_REQUESTS = 100
INFOS = {'uuid': '6fa459ea-ee8a-3ca4-894e-db77e160snap'}

LOCK = threading.Lock()
STATE: dict[str, Any] = {'users': [], 'load_delay': 0, 'fail': False}
STATS: dict[str, Any] = {
    'users_requests': 0,
    'failed_requests': 0,
    'pages': [],
    'queries': [],
}


def _reset_stats() -> None:
    STATS['users_requests'] = 0
    STATS['failed_requests'] = 0
    STATS['pages'] = []
    STATS['queries'] = []


SORT_INSENSITIVE = ('firstname', 'lastname', 'fullname', 'description')


def _collated(
    users: list[dict[str, Any]], order: str | None, reverse: bool
) -> list[Any]:
    def sql_order(user: dict[str, Any]) -> tuple[bool, str]:
        # ORDER BY NULLIF(lastname, ''): a user without one comes last
        return key('lastname', user)

    def key(column: str, user: dict[str, Any]) -> tuple[bool, str]:
        value = user.get(column)
        text = '' if value is None else str(value)
        if column in SORT_INSENSITIVE:
            text = text.casefold()
        return (text == '', unicodedata.normalize('NFKD', text))

    rows = sorted(users, key=sql_order)
    if order:
        return sorted(rows, key=lambda user: key(order, user), reverse=reverse)
    return rows[::-1] if reverse else rows


def _users(query: dict[str, list[str]]) -> dict[str, Any]:
    users = sorted(STATE['users'], key=lambda user: user['id'])
    if wanted := query.get('uuid'):
        keep = set(wanted[0].split(','))
        users = [user for user in users if user['uuid'] in keep]
    order = query['order'][0] if 'order' in query else None
    users = _collated(users, order, query.get('direction') == ['desc'])

    limit = int(query['limit'][0]) if 'limit' in query else None
    offset = int(query['offset'][0]) if 'offset' in query else 0
    STATS['users_requests'] += 1
    STATS['pages'].append([limit, offset])
    # the confd client always sends `recurse`: its value tells the tenant scope
    STATS['queries'].append(
        sorted(f'recurse={query[k][0].lower()}' if k == 'recurse' else k for k in query)
    )

    items = users[offset:] if not limit else users[offset : offset + limit]
    return {'items': items, 'total': len(users)}


class Handler(BaseHTTPRequestHandler):
    def _send(self, body: Any) -> None:
        payload = json.dumps(body).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self) -> None:
        url = urlparse(self.path)
        query = parse_qs(url.query)
        if url.path == '/1.1/users' and query.get('order') == ['id']:
            time.sleep(STATE['load_delay'])  # outside the lock: the stats stay readable
        with LOCK:
            if url.path == '/1.1/infos':
                self._send(INFOS)
            elif url.path == '/1.1/users':
                if STATE['fail'] or STATS['users_requests'] >= MAX_USERS_REQUESTS:
                    STATS['failed_requests'] += 1
                    self.send_error(503)
                    return
                self._send(_users(query))
            elif url.path.startswith('/1.1/users/'):
                wanted = url.path.rsplit('/', 1)[1]
                found = [
                    u for u in STATE['users'] if wanted in (u['uuid'], str(u['id']))
                ]
                if found:
                    self._send(found[0])
                else:
                    self.send_error(404)
            elif url.path == '/_stats':
                self._send(STATS)
            else:
                self.send_error(404)

    def do_PUT(self) -> None:
        if urlparse(self.path).path != '/_state':
            self.send_error(404)
            return

        length = int(self.headers.get('Content-Length', 0))
        state = json.loads(self.rfile.read(length))
        with LOCK:
            STATE.update(
                users=state['users'],
                load_delay=state.get('load_delay', 0),
                fail=state.get('fail', False),
            )
            with open(STATE_PATH, 'w') as f:
                json.dump(STATE, f)
            _reset_stats()
            self._send({})

    def log_message(self, *args: Any) -> None:
        # the container log is read when a test fails; keep it to the point
        pass


if __name__ == '__main__':
    if os.path.exists(STATE_PATH):
        with open(STATE_PATH) as f:
            STATE.update(json.load(f))
    # threading: a lookup that loads the snapshot and a test that reads the stats
    # reach the mock at the same time
    ThreadingHTTPServer(('0.0.0.0', PORT), Handler).serve_forever()
