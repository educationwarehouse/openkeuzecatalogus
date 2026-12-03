# Outbound link click tracking

Suppliers and SIVON want to know how often visitors click through to an external page, starting with
"Meer informatie bij de aanbieder" on the catalogue detail page. Outbound links therefore go through a
redirect route that counts the click first. The statistics themselves (clicks per day, week, month and
year) are a later step; this layer only records clicks.

## Flow

1. Before a page renders, each external URL on it gets a `tracked_link` row with its own `gid`, created
   on first use.
2. The page links to `/c/<link gid>?from=<placement>` instead of the external URL.
3. `GET /c/<link gid>` (`tracked_link_redirect` in `py4web/apps/_default/controllers/default.py`) stores
   one `tracked_link_click` row and redirects to the stored URL. `HEAD` requests from link checkers and
   prefetchers get the same redirect without a click being stored.

The redirect only goes to URLs stored in `tracked_link`, never to a URL taken from the request, so the
route cannot be used as an open redirect. An unknown link gid returns a 404. The route uses only the
`db` fixture, so no session, auth or route statistics are attached to a click.

A link only redirects while the site still shows its URL: its record is public and the field still
holds the URL, or `SITE_LINKS` still maps the name to it. Otherwise it returns a 404. Each catalogue
domain decides when its records are public through `public_record(gid)`.

Tracked links have `rel="nofollow"` and `/robots.txt` disallows `/c/`. Link scanners such as Outlook
Safe Links ignore both and can still add clicks.

Only absolute HTTP(S) URLs without whitespace or control characters are tracked. Other values, such as
a represented list "https://a, https://b", render as before without tracking. A stored URL that fails
this check is not redirected to.

Link lookups and inserts run in controllers and fixtures, never in templates: py4web hands the
database connection back to the pool before the template renders. Missing links are inserted in a
fixed order, so two requests creating the same links at once cannot deadlock.

## Data model

`tracked_link` holds one external URL for exactly one target (enforced by a check constraint):

- a **catalogue link**: `entity_kind` (`product`, `method` or `supplier`), `entity_gid` and `field_name`;
- a **site link**: a fixed `name` such as `nav.over_sivon`.

Each target and URL pair is unique. When a supplier changes a URL, rendering creates a new link with a
new gid. The old link keeps its URL, so earlier clicks stay attributed to the URL the visitor actually
opened, but it no longer redirects.

`tracked_link_click` stores `link_gid`, `clicked_at`, `placement` and `fallback`. Clicks are anonymous:
there is no session, user or school data.

## Placements

`from` names the place on the page where the link was clicked. Allowed values are `LinkPlacement` in
`shared_code/modules/link_tracking/types.py`:

| Placement         | Where                                                            |
| ----------------- | ---------------------------------------------------------------- |
| `detail_button`   | "Meer informatie bij de aanbieder" button on the detail page     |
| `detail_fields`   | URL fields in the detail page's specification and supplier lists |
| `compare`         | URL fields on the comparison page                                |
| `catalog_results` | Preview and demo links in the catalogue result cards             |
| `nav_desktop`     | Site links in the desktop navigation bar                         |
| `nav_mobile`      | Site links in the navigation drawer                              |
| `home_planning`   | Newsletter signup button in the homepage planning section        |

A missing or unknown `from` value still redirects; the click is then stored with an empty placement.

## Detail button fallback

The detail button links to the first filled field of `more_information`, `preview_digital_environment`
and `demo_environment_link`. A click with placement `detail_button` on a catalogue link for the preview
or demo field is stored with `fallback = true`. That way clicks on a preview or demo can be counted
separately, and suppliers without `more_information` can be found.

## Adding links

- Catalogue data: in the controller, build the hrefs for a page in one batch with
  `catalog_link_hrefs(entity_kind, placement, [(record gid, field name, value), ...])` from
  `common.models.link_tracking` and pass the result to the template. There, pass
  `link_hrefs.for_field(record gid, field name)` as `link_href` to `display_catalog_value`, or call
  `link_hrefs.href(...)` directly. Detail pages use `detail_links(...)` from `catalog_presentation`.
- Site links: add the URL to `SITE_LINKS` in `py4web/common/constants.py` and call
  `site_link_href(name, placement)` in the template; templates never import `SITE_LINKS` themselves.
  The `site_link_helpers` fixture passes the formatter through `template_inject`, so JSON responses
  never receive it. `common()`, `admin()` and `admin_or_supplier()` add it after `db` when a template is
  given, and so does the auth chain. On GET and HEAD it resolves the gids (once per process) and gives
  tracked hrefs. On other requests it gives the plain URLs, because creating a missing link commits and
  must not happen halfway through a form submission. Error pages are rendered through
  `render_template`, which provides the plain formatter by default.
  Links inside `<edwh-editable>` content cannot be tracked this way, because saved content replaces the
  template markup.
- A new placement must be added to `LinkPlacement` first; unknown values are stored as empty.
