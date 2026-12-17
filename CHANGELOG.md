# Changelog

## Unreleased

### Changed
- Add a **Discovery** tab to manage scan networks, device rules, and result retention.
- Show paginated **Discovered devices** with last-seen timestamps and filters.
- Import selected devices as Inventory hosts or members of active matched groups.
- Scope **Apply changes** to Discovery or the shared polling configuration.
- Store Discovery entries in MongoDB and include them in YAML exports.
- Restore saved configuration as drafts that require **Apply changes**.
- Support IPv6 addresses for Inventory hosts and group members.
- Share SNMP field validation and port defaults across Discovery, Inventory, and Groups.

### Fixed
- Use the configuration captured at Apply time for queued Discovery jobs.
- Recover from stalled standalone Redis reads during Apply.
- Apply group-to-host moves in one job with the updated connector.
- Reject duplicate IPv6 addresses on the same port across equivalent spellings.
- Refresh filtered Discovery results after an all-skipped import.

## [1.4.0]

### Changed
- serve the frontend from an unprivileged nginx with the production build instead of the webpack development server; the container starts immediately and runs with a read-only root filesystem
- the browser now calls the API on its own origin under `/api`, which the frontend nginx forwards to the backend (`BACKEND_URL`, default `http://ui-backend-entrypoint:5000`); the backend no longer needs to be reachable from the browser, and `REACT_APP_FLASK_PORT` is no longer used by the image
- add security headers (Content-Security-Policy without `unsafe-eval`, `X-Frame-Options`, `X-Content-Type-Options`, `Referrer-Policy`); the production bundle no longer contains `eval` source maps and is much smaller
- add `TRUSTED_PROXY_COUNT` (backend) and `TRUSTED_PROXY_CIDRS` (frontend) so the login rate limit is applied per client when the UI is behind a reverse proxy
- add optional `TRUSTED_PROXY_CIDRS` to the backend: `X-Forwarded-For` is trusted only when the connecting peer is inside these ranges (the frontend pods), so other callers cannot choose their rate-limit identity
- the UI can be served behind a TLS reverse proxy without patching the running pods
- the frontend nginx and the backend (gunicorn) now also listen on IPv6 when the pod has an IPv6 address; `BACKEND_URL` accepts bracketed IPv6 literals such as `http://[::1]:5000` and must use `http://` (the backend does not serve TLS)
- the backend trusts only `X-Forwarded-For` from the proxy, not `X-Forwarded-Proto`; the frontend nginx redirects (e.g. `/api` to `/api/`) are now relative

### Fixed
- fix profile search in the inventory matching profile names as substrings (e.g. `test` matched `snmpstring-test`): the warning no longer shows for unrelated profiles, and deleting or renaming such a profile no longer fails with a 500 error

## [1.3.2]

### Changed
- fix MIB component/object/index misalignment and truncated names in the expanded profiles table row

## [1.3.0]

### Changed
- adds optional value max oid to process to the inventory page

## [1.2.3]

### Changed
- fix button misalignment on multilines in table
- fix schedules not resuming for unchanged inventory records after Redis/RedBeat is reset while MongoDB data is preserved
- fix font flash on page switch by inlining Proxima Nova as WOFF2 instead of loading OTF files on demand
- add "Restore configuration" button to recover Profiles, Groups, and Inventory from section files on disk when MongoDB data is lost
- hide Logout button when authentication is disabled
- fix port being required when adding a Group inventory record
- fix Groups tab freezing for large device counts by paginating the group list and batching inventory-membership lookups
- add "Bulk add devices" to a group, supporting a manual grid or a pasted address list with shared SNMP config

## [1.2.1]

### Changed
- flask-cors to 6.0.0
- uuid to 14.0.0
- follow-redirects 1.16.0

## [1.2.0]

### Changed
- add fallback for MONGODB and REDIS connection strings, fix logging
- create MONGODB connection string from environment variables instead of full MONGO_URI variable
- create REDIS connection string from environment variables instead of full REDIS_URL variable
- add authorization mechanism

## [1.1.0]

### Changed
- add error handling for apply changes action
- after clicking 'Apply changes' workflow is initially attempting to create new job immediately, if it is impossible, schedule it for the future

## [1.0.2]

### Changed
- add CHANGELOG
- upgraded node version in github workflows to 20.12.0

### Upgraded github actions
- docker/setup-qemu-action to "3"
- docker/setup-buildx-action to "3.2.0"
- docker/metadata-action to "5.5.1"
- actions/setup-node to "4.0.2"
- actions/checkout to "4"
- cycjimmy/semantic-release-action to "4.1.0"
- semantic version to "21.1.1"
- semantic-release-replace-plugin to "1.2.7"

### upgraded devDependencies
- mongodb to "6.5.0"
- @splunk/babel-preset to "^4.0.0"
- enzyme-adapter-react-16 to "^1.15.8"
- node to "20.12.0"
- mongoose to "^8.3.0"
- lerna to "^8.1.2"
