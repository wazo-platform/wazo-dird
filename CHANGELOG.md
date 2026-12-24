# Changelog

## 27.01

* `POST /0.1/personal` and `POST /0.1/personal/import` now ignore a client `id`:
  the server assigns it. Before, it set the contact uuid, and the import
  rejected a row with an `id` that already existed.

## 26.12

* New endpoint `GET /0.1/metrics`: Prometheus metrics, without authentication.
  It is served by the `metrics` view plugin, disabled by default; enable it with
  `enabled_plugins: {views: {metrics: true}}`.

* New configuration keys `wazo_user_backend.contacts_cache_ttl` (seconds, default
  `60`, `0` disables), `contacts_cache_max_age` (seconds, default `600`),
  `contacts_cache_page_size` (default `5000`) and `contacts_cache_load_workers`
  (default `2`). A `wazo` source answers lookups, contact listings and favorites
  from a copy of its confd users, reloaded in the background after the TTL. A
  copy that reached the max age is not used: requests ask confd until a reload
  succeeds, also while confd is down.

* A `wazo` source now reads the users of its tenant only, not of its
  sub-tenants. Set `extra_search_params: {recurse: true}` on a source to read
  the sub-tenants as before; such a source has no user cache. A source with
  `auth: {username, password}` reads only the tenant of that user.

## 26.11

* `limit=0` now returns an empty page on all list endpoints. Before,
  `GET /0.1/phonebooks/<phonebook_uuid>/contacts`, the phonebook backend
  contact listing and the deprecated phonebook endpoints returned all items,
  and `GET /0.1/personal` returned a `400` error. Omit `limit` to get all
  items.

* The `/0.1/personal` endpoints, `GET /0.1/backends` and the deprecated
  `/0.1/tenants/<tenant>/phonebooks` endpoints now return errors in the
  standard format (`message`, `error_id`, `details`, `timestamp`). Before,
  they returned a `reason` field.

* The `/0.1/directories` lookup, reverse, favorites, personal and headers
  endpoints now return errors in the standard format (`message`, `error_id`,
  `details`, `timestamp`). Before, they returned a `reason` field.

* The `unknown-profile` error of the `/0.1/directories` endpoints and of the
  GraphQL `contacts` field now gives the profile name in `details.name`.
  Before, `GET /0.1/directories/<profile>/sources` and GraphQL gave it in
  `details.uuid`.

* `GET /0.1/backends/google/sources/<source_uuid>/contacts` now returns `503`
  when Google fails and `403` (`google-token-rejected`) when Google rejects the
  user's token. Its `search` parameter now matches the source's
  `searched_columns` (`name` by default).
* New configuration key `google_backend.contacts_cache_ttl`: how long each
  Google account's contacts are cached, in seconds (default `300`, `0`
  disables the cache).

## 26.10

* `POST /0.1/backends/wazo/sources` and
  `PUT /0.1/backends/wazo/sources/<source_uuid>` now restrict
  `first_matched_columns` to `exten` and `mobile_phone_number`, the only
  columns confd can match exactly. Any other column now returns a `400`
  error; previously it was accepted and silently matched nothing useful.
  Sources already stored are migrated: any other column is dropped from
  their `first_matched_columns`.

## 26.09

* Requests to wazo-auth now default to `localhost:80`, through nginx. Existing
  directory sources pointing at `localhost:9497` are migrated.

* `PUT /0.1/directories/favorites/<source>/<contact_id>` now returns `400` when
  the source rejects `contact_id` and `503` when the source cannot be reached,
  instead of storing a favorite that no listing could resolve. Use the
  `source_entry_id` returned by a lookup for a valid id.

* Contacts of a `wazo` source are now identified by the confd user `uuid`
  instead of the confd user `id`: `relations.source_entry_id` in REST results,
  `wazoSourceEntryId` in GraphQL results, and the id accepted by the favorites
  endpoints. The confd user id is still accepted but deprecated.

## 26.08

* New `rest_api.min_threads` option: threads kept ready at all times.
  `max_threads` is now a ceiling the pool grows to under load, not a fixed
  thread count.

## 26.07

* `POST /0.1/profiles` and `PUT /0.1/profiles/<profile_uuid>`
  * service configurations are now strictly validated; previously unrecognized fields were silently accepted:
    * unknown keys in a service configuration now return a `400` error;
    * the `options` field is now validated against a schema; unknown options now return a `400` error;
    * the `timeout` option, when provided, must be a number strictly greater than `0`;

## 26.02

* `POST` and `PATCH` request bodies to endpoints accepting JSON payload are systematically parsed as JSON, with or without a proper `Content-Type` header;
* `POST` and `PATCH` requests to endpoints accepting JSON payload and which are missing a body now return a `400` status response;
  previously those invalid requests could be treated as valid when Content-Type was missing and bodies were not parsed;

## 24.17

* `/0.1/backends/phonebook/sources`
  * `name` field is now read-only, and always reflect the underlying `phonebook` name;
    `name` field provided in `POST /0.1/backends/phonebook/sources` and `PUT /0.1/backends/phonebook/sources` requests are now ignored, and may result in an error in the future

* Changes to phonebook contact import API `POST /0.1/phonebooks/<uuid:phonebook_uuid>/contacts/import`
  * conflicting entries from imported contacts are now ignored and will not result in any error
  * any errors found in the contact import data will abort the import and result in a 400 error response
  * format of error responses changed, refer to API reference for details
  * successful response status code changed from 200 to 201, in concordance with the (previously incorrect) openapi specification

## 23.14

* Field `phonebook_uuid` of phonebook sources is now validated to depend on a valid phonebook
* Phonebook sources are now deleted along with the phonebook they depend upon
* Existing phonebook sources that cannot be resolved to a valid phonebook are deleted.

## 23.12

* Added new endpoint to phonebook backend API:
  * reading a contacts from a phonebook source: `GET /0.1/backends/phonebook/sources/<source_uuid>/contacts`

## 23.11

* Added new phonebook endpoints:

  * POST `/0.1/phonebooks`
  * GET `/0.1/phonebooks`
  * DELETE `/0.1/phonebooks/<phonebook_uuid>`
  * GET `/0.1/phonebooks/<phonebook_uuid>`
  * PUT `/0.1/phonebooks/<phonebook_uuid>`
  * POST `/0.1/phonebooks/<phonebook_uuid>/contacts/import`
  * POST `/0.1/phonebooks/<phonebook_uuid>/contacts`
  * GET `/0.1/phonebooks/<phonebook_uuid>/contacts`
  * DELETE `/0.1/phonebooks/<phonebook_uuid>/<phonebook_uuid>/contacts/<contact_id>`
  * GET `/0.1/phonebooks/<phonebook_uuid>/<phonebook_uuid>/contacts/<contact_id>`
  * PUT `/0.1/phonebooks/<phonebook_uuid>/<phonebook_uuid>/contacts/<contact_id>`

* Phonebook resources created through the previous API now also have a `uuid`
  identity attribute which can be used through this new API.

* The existing phonebook API (using `/tenant/<tenant_name>/phonebook` as base
  url and `<phonebook_id>` as resource identifier) is being deprecated in favour
  of this new API and will be removed in a future release.

* Creating a source of type 'phonebook' through endpoint `POST
  /0.1/backends/phonebook/sources` now requires a `phonebook_uuid` attribute in
  the resource description, which should point to an existing phonebook (created
  through the `/0.1/phonebooks` API).

  * phonebook sources previously created without a `phonebook_uuid` are now
    unsupported by further developments of the phonebook-related API feature,
    and should be updated with a valid `phonebook_uuid` attribute. A future release
    may include a database migration to remove `phonebook` sources missing that
    attribute.

## 23.01

* Bus configuration keys changes:

  * `exchange_name` now defaults to `wazo-headers`
  * `exchange_type` was removed
  * `exchange_durable` was removed

## 22.08

* The `config` endpoint is now accessible only by *master* tenant

## 22.03

* `rest_api` python module has been renamed and split to `http_server` and `http`

## 22.02

* `rest_api` field has been added to status resource

## 21.01

* Office365 and Google default source configuration has changed:

  * Google: format column `phone = {numbers_except_label[mobile][0]}`
  * Office365: format column `phone = {numbers_except_label[mobilePhone][0]}`

## 20.16

* Backend plugins now implement a new method: `match_all()`

## 20.11

* Added the following GraphQL attributes:

  * Contact object: `email`, `sourceEntryId`
  * WazoContact object: `userUuid`

## 20.09

* Added the following GraphQL attributes:

  * Contact object: `wazoSourceName`, `wazoBackend`

## 20.07

* Deprecate SSL configuration
* Added the following GraphQL attributes:

  * UserMe object: `contacts`
  * Contact object: `firstname`, `lastname`, `wazoReverse`

## 20.06

* Added a GraphQL endpoint in `/0.1/graphql`.

## 19.17

* Removed the following endpoints and migrated them to ``wazo-phoned``:

  * GET `/0.1/directories/input/<profile>/<user_uuid>/aastra`
  * GET `/0.1/directories/lookup/<profile>/<user_uuid>/aastra`
  * GET `/0.1/directories/lookup/<profile>/<user_uuid>/yealink`
  * GET `/0.1/directories/input/<profile>/<user_uuid>/snom`
  * GET `/0.1/directories/lookup/<profile>/<user_uuid>/snom`
  * GET `/0.1/directories/input/<profile>/<user_uuid>/polycom`
  * GET `/0.1/directories/lookup/<profile>/<user_uuid>/polycom`
  * GET `/0.1/directories/lookup/<profile>/<user_uuid>/gigaset`
  * GET `/0.1/directories/lookup/<profile>/<user_uuid>/htek`
  * GET `/0.1/directories/input/<profile>/<user_uuid>/cisco`
  * GET `/0.1/directories/lookup/<profile>/<user_uuid>/cisco`
  * GET `/0.1/directories/menu/<profile>/<user_uuid>/cisco`
  * GET `/0.1/directories/lookup/<profile>/<user_uuid>/thomson`

* Endpoint `/0.1/backends/wazo/sources/<source_uuid>/contacts` accepts a new `uuid` query string argument.

## 19.12

* Added a new endpoint to do lookups by the `user_uuid`

  * GET `/0.1/directories/lookup/<profile>/<user_uuid>`

## 19.10

* A new resource has been added to configure `office365` backends

  * POST `/0.1/backends/office365/sources`
  * GET `/0.1/backends/office365/sources`
  * GET `/0.1/backends/office365/sources/<source_uuid>`
  * DELETE `/0.1/backends/office365/sources/<source_uuid>`
  * PUT `/0.1/backends/office365/sources/<source_uuid>`

## 19.09

* The `id` column has been added to the `wazo` contact list

## 19.08

* A new resource has been added to list contacts from the `conference` backend

  * GET `/0.1/backends/conference/sources/<source_uuid>/contacts`

## 19.07

* The `personal` service and backend now uses the global `db_uri`. The `db_uri` field is no longer
  part of the body of a personal source
* The `phonebook` service and backend now uses the global `db_uri`. The `db_uri` field is no longer
  part of the body of a phonebook source
* A new resource has been added to configure `conference` backends

  * POST `/0.1/backends/conference/sources`
  * GET `/0.1/backends/conference/sources`
  * GET `/0.1/backends/conference/sources/<source_uuid>`
  * DELETE `/0.1/backends/conference/sources/<source_uuid>`
  * PUT `/0.1/backends/conference/sources/<source_uuid>`

## 19.06

* A new resource has been added to config lookup `profiles`

  * GET `/0.1/profiles`
  * POST `/0.1/profiles`
  * DELETE `/0.1/profiles/<profile_uuid>`
  * GET `/0.1/profiles/<profile_uuid>`
  * PUT `/0.1/profiles/<profile_uuid>`

## 19.05

* When performing `GET /directories/lookup/{profile}`, the backend type of every contact is now returned

* A new resource has been added to configure `displays`

  * POST `/0.1/displays`
  * GET `/0.1/displays`
  * DELETE `/0.1/displays/<display_uuid>`
  * GET `/0.1/displays/<display_uuid>`
  * PUT `/0.1/displays/<display_uuid>`

## 19.03

* A new resource has been added to configure `csv_ws` backends

  * POST `/0.1/backends/csv_ws/sources`
  * GET `/0.1/backends/csv_ws/sources`
  * GET `/0.1/backends/csv_ws/sources/<source_uuid>`
  * DELETE `/0.1/backends/csv_ws/sources/<source_uuid>`
  * PUT `/0.1/backends/csv_ws/sources/<source_uuid>`

* A new resource has been added to configure `csv` backends

  * POST `/0.1/backends/csv/sources`
  * GET `/0.1/backends/csv/sources`
  * GET `/0.1/backends/csv/sources/<source_uuid>`
  * DELETE `/0.1/backends/csv/sources/<source_uuid>`
  * PUT `/0.1/backends/csv/sources/<source_uuid>`

* A new resource has been added to configure `ldap` backends

  * POST `/0.1/backends/ldap/sources`
  * GET `/0.1/backends/ldap/sources`
  * GET `/0.1/backends/ldap/sources/<source_uuid>`
  * DELETE `/0.1/backends/ldap/sources/<source_uuid>`
  * PUT `/0.1/backends/ldap/sources/<source_uuid>`

* A new resource has been added to configure `personal` backends

  * POST `/0.1/backends/personal/sources`
  * GET `/0.1/backends/personal/sources`
  * GET `/0.1/backends/personal/sources/<source_uuid>`
  * DELETE `/0.1/backends/personal/sources/<source_uuid>`
  * PUT `/0.1/backends/personal/sources/<source_uuid>`

## 19.02

* A new resource has been added to list configured and loaded back-ends

  * GET `/0.1/backends`

* The phonebook API will now return a 404 when the tenant in the URL does not exist

  * POST `/0.1/tenants/<tenant_name>/phonebooks'
  * GET `/0.1/tenants/<tenant_name>/phonebooks'
  * DELETE `/0.1/tenants/<tenant_name>/phonebooks/<phonebook_id>'
  * GET `/0.1/tenants/<tenant_name>/phonebooks/<phonebook_id>'
  * PUT `/0.1/tenants/<tenant_name>/phonebooks/<phonebook_id>'
  * POST `/0.1/tenants/<tenant_name>/phonebooks/<phonebook_id>/contacts/import'
  * POST `/0.1/tenants/<tenant_name>/phonebooks/<phonebook_id>/contacts'
  * GET `/0.1/tenants/<tenant_name>/phonebooks/<phonebook_id>/contacts'
  * DELETE `/0.1/tenants/<tenant_name>/phonebooks/<phonebook_id>/<phonebook_id>/contacts/<contact_id>'
  * GET `/0.1/tenants/<tenant_name>/phonebooks/<phonebook_id>/<phonebook_id>/contacts/<contact_id>'
  * PUT `/0.1/tenants/<tenant_name>/phonebooks/<phonebook_id>/<phonebook_id>/contacts/<contact_id>'

* A new resource has been added to configure `phonebook` backends

  * POST `/0.1/backends/phonebook/sources`
  * GET `/0.1/backends/phonebook/sources`
  * GET `/0.1/backends/phonebook/sources/<source_uuid>`
  * DELETE `/0.1/backends/phonebook/sources/<source_uuid>`
  * PUT `/0.1/backends/phonebook/sources/<source_uuid>`

* A new resource has been added to configure `wazo` backends

  * POST `/0.1/backends/wazo/sources`
  * GET `/0.1/backends/wazo/sources`
  * GET `/0.1/backends/wazo/sources/<source_uuid>`
  * DELETE `/0.1/backends/wazo/sources/<source_uuid>`
  * PUT `/0.1/backends/wazo/sources/<source_uuid>`

## 16.16

* A new resource has been added to fetch the current configuration of xivo-dird

  * GET `/0.1/config`

## 16.14

* The `phonebook` backend has been removed in favor of the `dird_phonebook` backend.

## 16.12

* Added phonebook imports

  * POST `0.1/tenants/<tenant>/phonebooks/<phonebook_id>/contacts/import`

## 16.11

* Added a new internal phonebook with a CRUD interface
* Added a new backend to do lookups in the new phonebook

## 15.20

* The ldap plugins `ldap_network_timeout` default value has been incremented from 0.1 to 0.3 seconds

## 15.19

* Added the `voicemail` type in :ref:`dird-integration-views` configuration
* Removed reverse endpoints in REST API:

  * GET `/0.1/directories/reverse/<profile>/me`

## 15.18

* Added reverse endpoints in REST API:

  * GET `/0.1/directories/reverse/<profile>/<xivo_user_uuid>`
  * GET `/0.1/directories/reverse/<profile>/me`

## 15.17

* Added directories endpoints in REST API:

  * GET `/0.1/directories/input/<profile>/aastra`
  * GET `/0.1/directories/lookup/<profile>/aastra`
  * GET `/0.1/directories/input/<profile>/polycom`
  * GET `/0.1/directories/lookup/<profile>/polycom`
  * GET `/0.1/directories/input/<profile>/snom`
  * GET `/0.1/directories/lookup/<profile>/snom`
  * GET `/0.1/directories/lookup/<profile>/thomson`
  * GET `/0.1/directories/lookup/<profile>/yealink`

## 15.16

* Added more cisco endpoints in REST API:

  * GET `/0.1/directories/input/<profile>/cisco`
* Endpoint `/0.1/directories/lookup/<profile>/cisco` accepts a new `limit` and `offset` query string arguments.

## 15.15

* Added cisco endpoints in REST API:

  * GET `/0.1/directories/menu/<profile>/cisco`
  * GET `/0.1/directories/lookup/<profile>/cisco`

## 15.14

* Added more personal contacts endpoints in REST API:

  * GET `/0.1/personal/<contact_id>`
  * PUT `/0.1/personal/<contact_id>`
  * POST `/0.1/personal/import`
  * DELETE `/0.1/personal`

* Endpoint `/0.1/personal` accepts a new `format` query string argument.

## 15.13

* Added personal contacts endpoints in REST API:

  * GET `/0.1/directories/personal/<profile>`
  * GET `/0.1/personal`
  * POST `/0.1/personal`
  * DELETE `/0.1/personal/<contact_id>`

* Signature of backend method `list()` has a new argument `args`
* Argument `args` for backend methods `list()` and `search()` has a new key `token_infos`
* Argument `args` for backend method `load()` has a new key `main_config`
* Methods `__call__()` and `lookup()` of service plugin `lookup` take a new `token_infos`
  argument

## 15.12

* Added authentication on all REST API endpoints
* Service plugins receive the whole configuration, rather than only their own section
