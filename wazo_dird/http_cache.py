# Copyright 2026 The Wazo Authors  (see the AUTHORS file)
# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

import logging

from flask import Flask, Response, current_app, request

logger = logging.getLogger(__name__)

CACHE_CONTROL_CONFIG_KEY = 'cache_control_max_ages'


def sanitized_max_ages(raw: dict[str, object]) -> dict[str, int]:
    max_ages: dict[str, int] = {}
    for key, value in raw.items():
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            logger.warning(
                'ignoring rest_api.cache_control.%s: %r is not a non-negative '
                'number of seconds',
                key,
                value,
            )
            continue
        max_ages[key] = value
    return max_ages


def _cache_control_key_of(view: object) -> str | None:
    return getattr(getattr(view, 'view_class', None), 'cache_control_key', None)


def warn_unknown_keys(app: Flask) -> None:
    known = {_cache_control_key_of(view) for view in app.view_functions.values()}
    for key in sorted(app.config[CACHE_CONTROL_CONFIG_KEY].keys() - known):
        logger.warning(
            'ignoring rest_api.cache_control.%s: no loaded resource uses it', key
        )


def add_cache_control(response: Response) -> Response:
    """Mark a response as fresh for the max-age configured for its resource."""
    if request.method not in ('GET', 'HEAD') or response.status_code != 200:
        return response

    key = _cache_control_key_of(current_app.view_functions.get(request.endpoint or ''))
    max_age = current_app.config[CACHE_CONTROL_CONFIG_KEY].get(key)
    if max_age is None:
        return response

    # The response depends on the caller: a browser shared by two users must
    # not serve one user's cached response to the other.
    response.cache_control.private = True
    response.cache_control.max_age = max_age
    response.vary.update(('X-Auth-Token', 'Wazo-Tenant'))
    return response
