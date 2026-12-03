# Acceptance environments and install profiles

Each install takes a state of development and several install settings, all prompted by `edwh setup`
and read once at startup. The state of development sets the safety level and supplies defaults; the
install settings control behavior and can be overridden per install.

| Setting                        | Values                       | Default                                    |
| ------------------------------ | ---------------------------- | ------------------------------------------ |
| `STATE_OF_DEVELOPMENT`         | `ONT`, `TEST`, `ACC`, `PRD`  | asked                                      |
| `SITE_ACCESS`                  | `public`, `login`, `members` | `members` for `ACC`, else `public`         |
| `PRIVATE_APP_ENABLED`          | `1`, `0`                     | `1`, and `0` when `apps/private` is absent |
| `KENNISNET_CATALOGUE_BASE_URL` | Koppelpunt endpoint          | production endpoint when empty             |
| `ENTREE_ENABLED`               | `1`, `0`                     | `0` for `ACC`, else `1`                    |

Entree login is off on `ACC` by default because it would let any teacher create an account on an
invitation-only install. To turn it back on, set `ENTREE_ENABLED=1` and also `ENTREE_CLIENT_ENDPOINT`,
`ENTREE_CLIENT_ID` and `ENTREE_CLIENT_SECRET`, or rerun `edwh setup`, which asks for them once Entree
is enabled. Without all three client settings, Entree stays off without any warning.

`ACC` runs like production: debug mode, default passwords, auto-approval, and fake Entree are off,
and `edwh test.*` tasks are blocked. The former `DEMO` state no longer exists, so an `.env` with
`STATE_OF_DEVELOPMENT=DEMO` fails at startup and must be changed to `ACC`.

## Site access

`SITE_ACCESS` supports three modes: `public` keeps the catalogue open to everyone, `login` requires
an account on every page, and `members` restricts every page to admins, members of
`acceptance@internal`, and members of any organisation, supplier or teaching team (`{gid}@team`)
in the install's database.

The `SiteAccessGate` fixture in `py4web/common/fixtures/site_access.py` enforces this gate in
`common()` and on the few plain routes that unpack `site_access_fixtures()`. Public installs add no
fixture at all. `/auth/*` stays reachable so people can log in, register through an invitation, and
see the no-access page, and `/admin/stop_impersonate` stays reachable so an admin impersonating
someone without access can return to their own account. If a new route skips the gate without a
documented reason, `py4web/tests/test_site_access_route_guards.py` fails.

On a `members` install, the login page hides the sign-up button and says the environment is
invitation-only, while invitation emails link to the registration page instead. Registration accepts
only an email with a pending invitation or a domain belonging to an organisation or supplier in the
install. Other emails get an invitation-only error and no account. Pages carry `noindex`, responses
send `X-Robots-Tag`, and `robots.txt` disallows everything.

Never fill an acceptance install with a full production copy. Because any organisation or supplier
membership grants access, staff from every school and supplier would get in through their email
domain. Start from a fresh database and add only the organisations and suppliers that belong there.

## Acceptance banner and Koppelpunt endpoint

Every page on an `ACC` install shows a fixed "Acceptatieomgeving" banner and an `[ACC]` title
prefix.

For an `ACC` install, `edwh setup` prompts for the Koppelpunt ACC endpoint. Leave it empty to use
the production endpoint, as on every other install. The admin Kennisnet page shows the active
endpoint.

## Without the private app

With `PRIVATE_APP_ENABLED=0`, or when `apps/private` is missing (as in the public mirror), the
private app registers no routes and `/private/*` returns 404. Navigation and login copy drop the
Visie-keuzemodule, and `edwh setup` defaults `PDF_WORKERS` to `0`. Admin screens that only serve the
Visie-keuzemodule also return 404, and their tiles, buttons, and search results disappear: teaching
teams, decision processes, theme advice, location product usage, and the AI playground.

Shared fonts, favicons, and logos live in `_default/static`, so public pages do not depend on the
private app's static folder. Code cannot check hand-written links in editable content such as the
homepage, so review those when setting up an install without the private app.

## Setting up an acceptance install

1. Run `edwh setup` with `STATE_OF_DEVELOPMENT=ACC` and its own `PROJECT` and `APPLICATION_NAME`.
2. Start from a fresh database and add only the organisations and suppliers that belong there, with
   their email domains.
3. Set `KENNISNET_CATALOGUE_BASE_URL` to the Koppelpunt ACC endpoint once it is known.
4. Invite people without an organisation or supplier through Beheer → Gebruikers →
   Acceptatietesters → Uitnodigen. The invitation lets them register and makes them a member of
   `acceptance@internal`. For someone who already has an account on this install, grant the role
   through Beheer → Gebruikers → Rollen or run `edwh admin.grant-role <email> acceptance`; that
   command only works for existing accounts and answers "not found" otherwise.
