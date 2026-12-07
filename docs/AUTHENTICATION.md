# Authentication and Authorization

**Status:** Local password login, opaque sessions, logout, owner-managed staff lifecycle, controlled ownership transfer, staff password change, and authorization for the existing product, inventory, and sales routes are implemented. Frontend authentication and the planned dashboard, reorder, AI, purchasing, and reporting features are not implemented.

## Roles and permissions

Exactly two roles exist: `owner` and `staff`. Owner is the installation administrator; there is no separate admin role or general policy engine.

| Capability | Owner | Staff |
|---|---:|---:|
| Sign in and sign out | Yes | Yes |
| Change own password through the staff password-change endpoint | No | Yes |
| Create, list, retrieve, deactivate, or reactivate staff accounts | Yes | No |
| Transfer installation ownership to eligible staff | Yes | No |
| View products | Yes | Yes |
| Create, edit, or deactivate products | Yes | No |
| View inventory balances and movement history | Yes | Yes |
| Receive, issue, or adjust inventory | Yes | No |
| Create sales | Yes | No |
| Read sales history and individual sales | Yes | Yes |

Anonymous requests to protected business and staff-account routes are rejected. Backend dependencies enforce the permissions above; UI hiding is only a usability measure. `/health` remains public. Planned capabilities such as tracking activation, returns, dashboard/reorder, AI, purchasing, and reports are not currently available; their intended permissions do not mean those features are implemented.

## Accounts and credentials

- Local email/password accounts; normalize email consistently and enforce uniqueness.
- Hash passwords with Argon2id. Never store or return plaintext passwords.
- Passwords must be 12 to 128 characters. The current implementation does not require character-class combinations, enforce password history, or check a compromised-password blocklist. Password changes require confirmation. Passwords are never logged, exposed, or silently truncated.
- No public registration. Owner creates staff accounts, assigns initial or temporary credentials, views users, and deactivates/reactivates them. Staff cannot create accounts or change roles.
- Staff can change only their own password by providing the current password and a confirmed new password. A successful change clears the temporary-password requirement, revokes every session for that account including the current one, clears the cookie, and requires a fresh login.
- Staff created with temporary credentials are marked `must_change_password=true`. Login remains available so they can reach the password-change operation. The normal authenticated-principal dependency and owner-only mutation dependency reject temporary-password accounts on protected business routes; the password-change route uses a separate dependency that permits this limited operation. The login response identifies the temporary-password state.
- A deactivated account cannot log in or continue using sessions; deactivation revokes its active sessions.

## Owner bootstrap and recovery

The first owner is created by a one-time controlled installation/bootstrap command. The command prompts interactively for the email and hidden password/confirmation; authentication configuration is read from the process environment. It refuses if an owner already exists. There are no shipped default credentials, and bootstrap secrets are not logged.

### Initial owner command

Run the interactive bootstrap from the repository root with the backend dependencies installed:

```text
python -m backend.app.bootstrap_owner
```

Set `STOCKWISE_AUTH_ENVIRONMENT` to `development`, `test`, or `production` in the protected process environment before running it. The command prompts for the owner's email and reads the password and confirmation without echoing them. Do not pass credentials as command-line arguments, place them in shell history, or enable shell/process diagnostics that capture prompt input. The command has no default credentials and prints neither passwords nor password hashes. It uses the database selected by the existing `DATABASE_URL` setting. A SQLite partial unique index enforces at most one owner, including when bootstrap processes race; multiple staff accounts remain allowed.

There is no owner password-recovery endpoint or self-service reset flow. Any operator recovery procedure must be separately documented and must not be treated as an implemented application feature.

### Controlled ownership transfer

`POST /api/v1/users/transfer-ownership` is available only to the current owner and requires the configured trusted Origin. The request names an active staff account that has completed any required temporary-password change and supplies the current owner's password for reauthentication. The transfer runs atomically: the current owner becomes staff, the eligible target becomes the sole owner, all sessions for both accounts are revoked, and an immutable `ownership_transfers` audit row records the previous owner, new owner, and UTC transfer time. The response clears the current session cookie; both accounts must sign in again. Passwords and session tokens are never written to the audit record. Owner password recovery remains a separate, unimplemented operator procedure.

Failed or successful ownership-transfer reauthentication attempts are recorded in `ownership_transfer_attempts` with the owner ID, a hashed peer address, and UTC timestamp. The service uses a SQLite `BEGIN IMMEDIATE` transaction to atomically enforce at most five attempts per owner and thirty per peer during a rolling 15-minute window. Expired attempt rows are pruned on the next request. Worker processes sharing the same SQLite database share these limits; separate database files do not.

## Sessions

- Use an opaque cryptographically random session token in an HttpOnly cookie; store only a token hash in the database.
- Absolute lifetime: 12 hours. Idle timeout: 30 minutes.
- Support logout and server-side revocation. Reject revoked, expired, or inactive-user sessions.
- Cookie is `Secure` in HTTPS production and uses an intentional `SameSite` policy.
- Require an exact configured trusted `Origin` for login, password change, logout, and owner-only mutation requests. Requests with `Sec-Fetch-Site: cross-site` are rejected on those operations. Missing trusted-origin configuration fails closed. Read requests rely on session and role authorization and do not require an Origin header.
- Apply authentication-attempt rate limiting. Do not reveal whether an email exists in login error responses.

Activity writes may contend with SQLite business writes. Keep session updates short and consider a documented update threshold that does not weaken the 30-minute idle policy. Verify expiry boundaries and concurrency.

### Implemented authentication endpoints and configuration

- `POST /api/v1/auth/login` accepts email and password, returns the user's ID, normalized email, role, and temporary-password flag, and places the opaque token in the session cookie.
- `GET /api/v1/auth/me` validates the current session and returns that same safe identity.
- `POST /api/v1/auth/password` lets an authenticated staff member change their own password. It requires the current password and matching new password confirmation. Success revokes all account sessions, including the current session, clears the cookie, and requires a fresh login.
- `POST /api/v1/users` creates a staff-only account. The server assigns the role. `must_change_password` defaults to true; the login response reports this state, and protected routes block temporary-password accounts until the password changes.
- `GET /api/v1/users` and `GET /api/v1/users/{user_id}` list and retrieve staff accounts for the owner only. `PATCH /api/v1/users/{user_id}/status` deactivates or reactivates an existing staff account. Owner records are never included or targetable through these operations.
- `POST /api/v1/users/transfer-ownership` transfers ownership to an active staff account that has completed password setup. The owner reauthenticates with their current password; transfer demotes the former owner to staff, revokes both accounts' sessions, writes immutable audit history, and clears the current cookie.
- Staff creation and status changes require the owner principal; lifecycle mutations also require the configured trusted Origin. Temporary-password state is stored in Alembic revision `0005_staff_lifecycle`; existing accounts migrate with the flag false.
- `POST /api/v1/auth/logout` revokes only the token in the current cookie and clears it. Repeated logout is safe.
- Set `STOCKWISE_AUTH_ENVIRONMENT` to `development`, `test`, or `production` and set `STOCKWISE_AUTH_ALLOWED_ORIGINS` to a comma-separated exact origin allowlist, including scheme and port where applicable (for example, `http://localhost:5173`). Missing origin configuration fails closed. Login, password change, logout, and owner-only mutations require a matching `Origin`; requests marked `Sec-Fetch-Site: cross-site` are rejected for these operations.
- `STOCKWISE_AUTH_SESSION_COOKIE_NAME` may select the cookie name; the default is `stockwise_session`. Cookies use `HttpOnly`, `SameSite=Lax`, `Path=/`, and a 12-hour max age. `Secure` is enabled automatically when the environment is `production`.
- Production authentication rejects requests unless the application sees HTTPS and every configured trusted origin is HTTPS. When TLS terminates at a reverse proxy, configure the ASGI server to trust forwarded protocol headers only from that proxy.
- Session creation and validation store UTC timestamps as naive UTC, matching the existing SQLite convention. Activity is updated on each successful validation; the fixed absolute expiry is never extended. Authentication uses a separate short-lived SQLAlchemy session and closes it before returning the principal to downstream route handling.
- Login failures are limited to five per normalized email/peer pair and thirty per peer in a rolling 15-minute window. This limiter is process-local, in-memory, and bounded; it does not coordinate multiple worker processes or survive restarts. Deployments must configure trusted proxy handling so `request.client.host` reflects the actual network peer rather than an untrusted forwarded header. No automatic login retries are performed.
- Ownership-transfer attempt rows are database-backed and shared across worker processes using the same SQLite file. The database must be migrated through revision `0010_shared_owner_transfer_rate_limit` before deploying this behavior. Multiple app replicas with separate database files do not share counters and are not supported by the SQLite deployment topology.

## Database session separation

Authentication lookup must use a separate short-lived SQLAlchemy session from business writes. It validates the token/user, updates activity as appropriate, returns an immutable principal, and closes before the route obtains/uses its business write session. This preserves the inventory service's `BEGIN IMMEDIATE` ordering and prevents auth queries from leaving that session in SQLAlchemy autobegin.

## API errors and logging

- 401: missing, invalid, expired, or revoked session; inactive user.
- 403: authenticated role is not allowed.
- 404: resource not found.
- 409: business/idempotency/stale-state conflict.
- 422: invalid request.
- Internal failures must not reveal database details, password hashes, token values, cookies, or secrets.

## Authorization coverage and remaining gaps

The repository contains tests for login and generic failures, email normalization, bootstrap guards, password rules, hash-only token storage, cookie attributes, Origin checks, rate limits, session idle/absolute expiry, revocation, inactive-user rejection, UTC normalization, auth-session closure before downstream work, staff lifecycle, ownership transfer, and owner/staff authorization for product, inventory, and sales routes. This describes test coverage in source; it does not assert that tests were run. Frontend authentication, owner password recovery, and the planned business capabilities listed above remain unimplemented.
