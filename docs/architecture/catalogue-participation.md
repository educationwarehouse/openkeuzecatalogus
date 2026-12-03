# Catalogue participation

## Import

Administrators upload a UTF-8, comma-separated CSV at **Leermiddelen > Catalogusdeelname
importeren** (`/admin/supplier-catalogue-import`), review supplier matches and statuses,
then confirm. Rows can be skipped and missing suppliers created.

The required columns are `officiele_naam` (the client's supplier name), `edu_v_naam`
(the platform supplier name), and `status`. The optional columns `aanleverroute`,
`verwacht_zichtbaar` and `leidende_bron` describe how a supplier delivers its data.
Column order is free and other columns are ignored. A downloadable example covers
all four statuses.

`edu_v_naam` may list several spellings separated by `/`. All Edu-V names and the
official name are matched against normalized platform and endpoint publisher names,
and against the names stored by earlier imports. Ambiguous matches require a manual
selection. New suppliers use the first Edu-V name, or the official name while the
Edu-V name is empty.

The status is stored on the supplier as a new effective-dated version. The official
name, the Edu-V names and the optional columns go into `supplier_participation` as
plain text, one row per supplier. Each import overwrites that row, so it has no
history. Other supplier fields and suppliers outside the upload are left alone, and
reimporting unchanged data changes nothing. Uploads are limited to 5 MB and 1000
suppliers.

## Statuses

Statuses can be overridden during import or in the supplier editor.

| CSV status         | Stored status     |
| ------------------ | ----------------- |
| Beschikbaar        | `participating`   |
| Binnenkort gedeeld | `soon`            |
| In gesprek         | `in_conversation` |
| Onbekend           | `unknown`         |

Status values are case-insensitive and surrounding whitespace is ignored. Missing
or invalid statuses are rejected with a row number rather than guessed.

## Widget

Product and method overviews show **Beschikbaar**, **Binnenkort gedeeld** and
**In gesprek**, with counts and alphabetically sorted supplier names.

Public products determine availability, overriding stored status. Otherwise only
`soon` and `in_conversation` appear. Each supplier appears once; `participating`
without public products does not qualify as available.

The card sits beside the catalogue heading. Both the coloured segments and their
legend labels open a supplier list, anchored below the bar on desktop and displayed
as a modal bottom sheet on mobile. The sheet occupies at most 60% of the viewport;
long lists scroll inside it. Close it with the close button, Escape or a click outside.
Empty categories remain available and explain that no suppliers are listed.

Administrators can edit the title, introduction, contact text and link, and empty
category message with Content Editable. These regions share the
`components/catalogue_participation` scope across both catalogue pages. In edit mode,
administrators edit the empty category message on the card. The same message appears
in each empty list. The category dialogs stay closed while editing so the editor tools
remain usable.
Counts, category labels and supplier names remain backend-managed.

The design includes expected sharing dates, but the backend currently supplies only
supplier names and participation statuses. No dates are displayed until those are
available from the data model.
