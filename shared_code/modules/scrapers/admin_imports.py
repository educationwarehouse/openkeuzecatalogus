"""Shared supplier import helpers used by admin interfaces."""

import json
import typing as t
import uuid
from collections import Counter

from more_itertools import flatten
from pgskewer.helpers import queue_job
from typedal import QueryBuilder, TypeDAL

from shared_code.data_model import AnyDict
from shared_code.data_model.representers import dutch_date
from shared_code.data_model.tables import (
    ImporterRun,
    ImporterRunEvent,
    Supplier,
)
from shared_code.modules.scrapers.errors import ImportWarningCode
from shared_code.modules.scrapers.kennisnet_import import KENNISNET_IMPORTER_TYPES

Unset = t.NewType("Unset", object)

# A running job refreshes its heartbeat every 30 seconds; `fail_abandoned_jobs` fails it after 5 minutes without one.
STALLED_WORKER_SECONDS = 90

UNSET_SENTINEL = Unset({})


class SupplierImportPollContext(t.TypedDict):
    """Template context for the supplier import poll partial."""

    job_key: str
    status: str
    status_message: str
    pgqueuer_status: str
    supplier_gid: str
    supplier_name: str
    poll_url: str
    result_pretty: str | None
    progress: dict[str, int] | None
    stalled_seconds: int | None
    document_title: str


class PendingJob(t.TypedDict):
    """Queue state of a job that has not produced a result yet."""

    status: str
    stalled_seconds: int | None


class RunStatus(t.TypedDict):
    """Display status metadata for one importer run."""

    label: str
    badge_class: str


class ImportErrorGroup(t.TypedDict, total=False):
    """Aggregated error-count row for one importer run."""

    error_code: str
    count: int


class ImportMetricValue(t.TypedDict):
    """One labeled metric value within a count group."""

    label: str
    value: int


class ImportCountGroup(t.TypedDict):
    """Grouped count stats for one subject in the importer run view."""

    count_type: str
    count_key: str
    label: str
    metrics: list[ImportMetricValue]


class KennisnetValidationError(t.TypedDict):
    """One rejected product row for an import result."""

    row_index: int
    messages: list[str]
    source_row: str | None


class KennisnetValidationErrorGroup(t.TypedDict):
    """Rejected product rows grouped by supplier."""

    supplier_gid: str
    supplier_name: str
    errors: list[KennisnetValidationError]


class SkipReason(t.TypedDict):
    """One reason a row was left out of an import, using the warning-tab code."""

    code: str
    label: str


class SkippedImportItem(t.TypedDict):
    """One skipped method or product with every reason it was left out."""

    olid: str
    name: str
    reasons: list[SkipReason]


class SkippedImportGroup(t.TypedDict):
    """Skipped rows of one entity type for one supplier."""

    supplier_gid: str | None
    supplier_name: str
    entity_type: str
    items: list[SkippedImportItem]


class SkippedImportCount(t.TypedDict):
    """Number of skipped rows of one entity type, for overviews that leave details to the export."""

    entity_type: str
    count: int


class SerializedImporterRun(t.TypedDict):
    """Template-friendly representation of one importer run."""

    gid: str
    started_at: str
    finished_at: str
    duration_ms: int
    duration_label: str
    trigger: str | None
    success: bool
    status: RunStatus
    failure_message: str | None
    warnings: list[dict[str, object]]
    count_groups: list[ImportCountGroup]
    error_groups: list[ImportErrorGroup]
    validation_errors: list[KennisnetValidationError]
    skipped_counts: list[SkippedImportCount]


class ImporterRunSummary(t.TypedDict):
    """One importer run as listed in an import history table."""

    gid: str
    run_key: str
    started_at: str
    duration_label: str
    trigger: str | None
    file_name: str | None
    status: RunStatus


class ImporterRunPage(t.TypedDict):
    """One page of an import history table."""

    runs: list[ImporterRunSummary]
    page: int
    page_count: int
    run_count: int


class KennisnetImportPollContext(t.TypedDict):
    """Template context for one queued Kennisnet batch import."""

    status: str
    status_message: str
    pgqueuer_status: str
    job_key: str
    poll_url: str
    progress: dict[str, int] | None
    stalled_seconds: int | None
    document_title: str


class KennisnetCoverageGroup(t.TypedDict):
    """One coverage category with its observed Kennisnet publishers."""

    label: str
    publishers: list[dict[str, object]]


class KennisnetSupplierOutcome(t.TypedDict):
    """Method and product change counters for one imported supplier."""

    supplier_gid: str
    supplier_name: str
    methods: dict[str, int]
    products: dict[str, int]
    method_examples: dict[str, list[dict[str, str]]]
    product_examples: dict[str, list[dict[str, str]]]


def can_start_import(supplier: Supplier) -> bool:
    """Return whether a supplier row is configured for Edu-V imports."""
    if supplier.endpoint_type in KENNISNET_IMPORTER_TYPES:
        return bool(str(supplier.endpoint_publisher or "").strip())
    return bool(supplier.endpoint_type != "none" and supplier.endpoint_base_url)


def start_import_for_supplier(db: TypeDAL, supplier: Supplier) -> str:
    """Start an Edu-V import through the backend hook and return the job key."""
    job_key = str(uuid.uuid7())
    queue_job(
        db,
        f"start_importer_{supplier.endpoint_type}",
        payload={
            "supplier_gid": supplier.gid,
            "base_url": supplier.endpoint_base_url,
            "endpoint_publisher": supplier.endpoint_publisher,
            "endpoint_uses_pagination": supplier.endpoint_uses_pagination,
            "endpoint_token_url": supplier.endpoint_token_url,
            "endpoint_client_id": supplier.endpoint_client_id,
            "endpoint_type": supplier.endpoint_type,
            # not passed directly via pgq for some reason:
            "job_key": job_key,
        },
        dill=True,
        unique_key=job_key,
    )
    return job_key


def finished_importer_runs(
    gid: str | Unset | None = UNSET_SENTINEL,
    supplier_gid: str | Unset | None = UNSET_SENTINEL,
) -> QueryBuilder[ImporterRun]:
    """Return importer runs that reached a terminal phase."""
    query = ImporterRun.where(ImporterRun.phase.belongs(("completed", "failed")))
    if gid is not UNSET_SENTINEL:
        query = query.where(gid=gid)
    if supplier_gid is not UNSET_SENTINEL:
        query = query.where(supplier_gid=supplier_gid)
    return query


def _validation_error_groups(error_rows: t.Iterable[ImporterRunEvent]) -> list[KennisnetValidationErrorGroup]:
    """Group preloaded source-row validation errors by supplier."""
    groups: dict[str, KennisnetValidationErrorGroup] = {}
    for error_row in error_rows:
        details = t.cast(AnyDict, (error_row.details or {}).get("error_details") or {})
        row_index = details.get("row_index")
        messages = details.get("messages")
        if (
            not isinstance(row_index, int)
            or not isinstance(messages, list)
            or not all(isinstance(message, str) for message in messages)
        ):
            continue
        source_row = details.get("source_row")

        supplier_name = error_row.supplier_name or "Onbekende leverancier"
        supplier_gid = error_row.supplier_gid or supplier_name
        group = groups.setdefault(
            supplier_gid,
            KennisnetValidationErrorGroup(
                supplier_gid=supplier_gid,
                supplier_name=supplier_name,
                errors=[],
            ),
        )
        group["errors"].append(
            KennisnetValidationError(
                row_index=row_index,
                messages=messages,
                source_row=json.dumps(source_row, ensure_ascii=False, indent=2)
                if isinstance(source_row, dict)
                else None,
            )
        )

    for group in groups.values():
        group["errors"].sort(key=lambda error: error["row_index"])
    return list(groups.values())


def importer_count_rows(*run_gids: str) -> dict[str, list[ImporterRunEvent]]:
    """Load metric events grouped by importer run identifier."""
    rows = (
        ImporterRunEvent.where(ImporterRunEvent.run_gid.belongs(run_gids))
        .where(event_type="metric")
        .select(
            ImporterRunEvent.run_gid,
            ImporterRunEvent.scope_type,
            ImporterRunEvent.scope_key,
            ImporterRunEvent.scope_label,
            ImporterRunEvent.metric,
            ImporterRunEvent.value,
            orderby=(
                ImporterRunEvent.run_gid,
                ImporterRunEvent.scope_type,
                ImporterRunEvent.scope_label,
                ImporterRunEvent.scope_key,
                ImporterRunEvent.metric,
            ),
        )
        .collect()
    )
    return rows.group_by_value("run_gid")


def importer_error_rows(*run_gids: str) -> dict[str, list[ImporterRunEvent]]:
    """Load error events grouped by importer run identifier."""
    if not run_gids:
        return {}

    rows = (
        ImporterRunEvent.where(ImporterRunEvent.run_gid.belongs(run_gids))
        .where(event_type="error")
        .select(ImporterRunEvent.run_gid, ImporterRunEvent.metric)
        .collect()
    )
    return rows.group_by_value("run_gid")


def importer_event_count(run_gid: str, event_type: str, metric: str | None = None) -> int:
    """Count one run's events for a tab badge without loading the events themselves."""
    query = ImporterRunEvent.where(run_gid=run_gid).where(event_type=event_type)
    if metric:
        query = query.where(metric=metric)

    return query.count()


def importer_row_validation_error_count(run_gid: str) -> int:
    """Count the row validation errors that the validation tab and export can show.

    Method-level validation events carry no row details, so they are left out, matching
    `_validation_error_groups`. Only the JSON shape is inspected, so the stored source
    rows are never loaded.
    """
    db = ImporterRunEvent._db
    assert db, "Counting validation errors needs the importer event table to be bound to a database"

    rows = db.executesql(
        t"""
        SELECT COUNT(*)
        FROM importer_run_event
        WHERE run_gid = {run_gid}
          AND event_type = 'error'
          AND metric = 'row_validation_failed'
          AND json_typeof(details::json -> 'error_details' -> 'row_index') = 'number'
          AND json_typeof(details::json -> 'error_details' -> 'messages') = 'array'
        """
    )

    return int(rows[0][0])


def importer_validation_errors(*run_gids: str) -> dict[str, list[KennisnetValidationError]]:
    """Load row-validation errors grouped by importer run identifier."""
    rows = (
        ImporterRunEvent.where(ImporterRunEvent.run_gid.belongs(run_gids))
        .where(event_type="error")
        .where(metric="row_validation_failed")
        .select(
            ImporterRunEvent.run_gid,
            ImporterRunEvent.supplier_gid,
            ImporterRunEvent.supplier_name,
            ImporterRunEvent.details,
            orderby=(ImporterRunEvent.run_gid, ImporterRunEvent.supplier_name, ImporterRunEvent.id),
        )
        .collect()
    )
    return {
        run_gid: list(flatten(group["errors"] for group in _validation_error_groups(error_rows)))
        for run_gid, error_rows in rows.group_by_value("run_gid").items()
    }


def _skip_reason(code: object) -> SkipReason:
    """Describe a stored skip-reason code with its Dutch warning label."""
    raw_code = str(code)
    try:
        label = ImportWarningCode(raw_code).label_nl
    except ValueError:
        label = raw_code
    return SkipReason(code=raw_code, label=label)


def skipped_items(details: AnyDict | None) -> list[SkippedImportItem]:
    """Parse the skipped rows stored in one skipped event."""
    raw_items = (details or {}).get("items")
    if not isinstance(raw_items, list):
        return []

    items: list[SkippedImportItem] = []
    for raw_item in raw_items:
        if not isinstance(raw_item, dict):
            continue

        raw_reasons = raw_item.get("reasons")
        reasons = [_skip_reason(code) for code in raw_reasons] if isinstance(raw_reasons, list) else []
        items.append(
            SkippedImportItem(
                olid=str(raw_item.get("olid") or ""),
                name=str(raw_item.get("name") or "Onbekend"),
                reasons=reasons,
            )
        )
    return items


def importer_skipped_groups(
    *run_gids: str,
    supplier_gid: str | None = None,
) -> dict[str, list[SkippedImportGroup]]:
    """Load skipped rows grouped by importer run, then by supplier and entity type."""
    if not run_gids:
        return {}

    query = ImporterRunEvent.where(ImporterRunEvent.run_gid.belongs(run_gids)).where(event_type="skipped")
    if supplier_gid:
        query = query.where(supplier_gid=supplier_gid)

    rows = query.select(
        orderby=(ImporterRunEvent.run_gid, ImporterRunEvent.supplier_name, ImporterRunEvent.entity_type)
    ).collect()

    return {
        run_gid: [
            SkippedImportGroup(
                supplier_gid=row.supplier_gid,
                supplier_name=row.supplier_name or "Onbekende leverancier",
                entity_type=row.entity_type,
                items=skipped_items(row.details),
            )
            for row in run_rows
        ]
        for run_gid, run_rows in rows.group_by_value("run_gid").items()
    }


def importer_skipped_counts(*run_gids: str) -> dict[str, list[SkippedImportCount]]:
    """Count skipped rows per importer run and entity type, without loading the per-row details."""
    if not run_gids:
        return {}

    rows = (
        ImporterRunEvent.where(ImporterRunEvent.run_gid.belongs(run_gids))
        .where(event_type="skipped")
        .select(
            ImporterRunEvent.run_gid,
            ImporterRunEvent.entity_type,
            ImporterRunEvent.value,
            orderby=(ImporterRunEvent.run_gid, ImporterRunEvent.entity_type),
        )
        .collect()
    )

    counts_by_run: dict[str, dict[str, int]] = {}
    for row in rows:
        run_counts = counts_by_run.setdefault(row.run_gid, {})
        run_counts[row.entity_type] = run_counts.get(row.entity_type, 0) + int(row.value or 0)

    return {
        run_gid: [SkippedImportCount(entity_type=entity_type, count=count) for entity_type, count in run_counts.items()]
        for run_gid, run_counts in counts_by_run.items()
    }


def importer_run_has_skipped(run_gid: str, supplier_gid: str | None = None) -> bool:
    """Return whether an importer run recorded skipped rows, without loading their details."""
    query = ImporterRunEvent.where(run_gid=run_gid, event_type="skipped")
    if supplier_gid:
        query = query.where(supplier_gid=supplier_gid)
    return query.exists()


def _serialize_kennisnet_import_run(
    run: ImporterRun,
    extras: tuple[str, ...] | None = None,
) -> SerializedImporterRun:
    """Load reporting facts for one aggregate Kennisnet import."""
    return _serialize_kennisnet_import_runs(run, extras=extras)[run.gid]


def _serialize_kennisnet_import_runs(
    *runs: ImporterRun, extras: tuple[str, ...] | None = None
) -> dict[str, SerializedImporterRun]:
    if not runs:
        return {}
    run_gids = [_.gid for _ in runs]

    default_extras = ("counts", "errors", "validation", "warnings")
    extras = default_extras if extras is None else extras
    include_warnings = "warnings" in extras

    count_rows_by_run = importer_count_rows(*run_gids) if "counts" in extras else {}
    error_rows_by_run = importer_error_rows(*run_gids) if "errors" in extras else {}
    validation_errors_by_run = importer_validation_errors(*run_gids) if "validation" in extras else {}
    skipped_counts_by_run = importer_skipped_counts(*run_gids) if "skipped" in extras else {}

    # A run can hold thousands of warnings; without the "warnings" extra only their presence is checked.
    if include_warnings:
        serialized_runs = ImporterRun.where(ImporterRun.gid.belongs(run_gids)).join("warnings").collect()
        warning_run_gids: set[str] = set()
    else:
        serialized_runs = runs
        warning_run_gids = _run_gids_with_events(run_gids, "warning")

    return {
        run.gid: serialize_run(
            run,
            count_rows=count_rows_by_run.get(run.gid, []),
            error_rows=error_rows_by_run.get(run.gid, []),
            validation_errors=validation_errors_by_run.get(run.gid, []),
            skipped_counts=skipped_counts_by_run.get(run.gid, []),
            include_warnings=include_warnings,
            has_warnings=run.gid in warning_run_gids,
        )
        for run in serialized_runs
    }


def pending_job(db: TypeDAL, job_key: str) -> PendingJob | None:
    """Return the queue state of a job without a result, flagging a worker that stopped sending heartbeats."""
    # TODO(PR157 #15): read result and queue status atomically to avoid reporting completion as missing.
    rows = db.executesql(
        """
        SELECT status, EXTRACT(EPOCH FROM NOW() - heartbeat)::integer
            FROM pgqueuer
            WHERE dedupe_key = %(job_key)s
            LIMIT 1;
        """,
        placeholders={"job_key": job_key},
    )
    if not rows:
        return None

    status, heartbeat_age = rows[0]
    stalled = status == "picked" and heartbeat_age is not None and heartbeat_age > STALLED_WORKER_SECONDS
    return {"status": str(status), "stalled_seconds": int(heartbeat_age) if stalled else None}


def live_import_progress(job_key: str) -> dict[str, int] | None:
    """Return the progress snapshot an import stores while its images upload."""
    run = ImporterRun.where((ImporterRun.job_key == job_key) & (ImporterRun.phase == "images")).first()
    if not run:
        return None

    event = ImporterRunEvent.where(
        (ImporterRunEvent.run_gid == run.gid)
        & (ImporterRunEvent.event_type == "progress")
        & (ImporterRunEvent.metric == "live")
    ).first()
    if not event or not event.details:
        return None

    return t.cast(dict[str, int], event.details | {"image_suppliers_completed": int(event.value or 0)})


def import_document_title(
    subject: str,
    status: str,
    status_message: str,
    progress: dict[str, int] | None = None,
    stalled_seconds: int | None = None,
) -> str:
    """Summarize the import state for the browser tab, so it can be followed from another tab."""
    if status == "success":
        return f"✓ {status_message} · {subject}"
    elif status == "failure":
        return f"✗ {status_message} · {subject}"
    elif stalled_seconds is not None:
        return f"⚠ Achtergrondtaak reageert niet · {subject}"
    elif progress and progress.get("image_suppliers_total"):
        completed = progress.get("image_suppliers_completed", 0)
        return f"⏳ Afbeeldingen {completed}/{progress['image_suppliers_total']} · {subject}"
    elif progress and progress.get("images_total"):
        percentage = progress.get("images_processed", 0) * 100 // progress["images_total"]
        return f"⏳ Afbeeldingen {percentage}% · {subject}"
    else:
        return f"⏳ {status_message} · {subject}"


def build_supplier_import_poll_context(supplier: Supplier, job_key: str, poll_url: str) -> SupplierImportPollContext:
    """Build a small template context for the OL-style supplier import poll."""
    db = Supplier._db
    assert db, "can't continue without a db"

    supplier_name = str(supplier.name or supplier.gid)
    subject = f"Import {supplier_name}"

    result = db.executesql(
        """
        SELECT status, result
            FROM pgqueuer_result
            WHERE unique_key = %(job_key)s
            LIMIT 1;
        """,
        placeholders={"job_key": job_key},
    )
    if result:
        job_status, result_json = result[0]
        status = "success" if job_status == "successful" else "failure"
        status_message = "Import voltooid" if job_status == "successful" else "Import mislukt"
        return {
            "status": status,
            "status_message": status_message,
            "pgqueuer_status": str(job_status),
            "supplier_gid": supplier.gid,
            "supplier_name": supplier_name,
            "poll_url": poll_url,
            "job_key": job_key,
            "result_pretty": format_job_result(result_json),
            "progress": None,
            "stalled_seconds": None,
            "document_title": import_document_title(subject, status, status_message),
        }

    pending = pending_job(db, job_key)
    if not pending:
        status_message = "Import is uit de wachtrij verwijderd"
        return {
            "status": "failure",
            "status_message": status_message,
            "pgqueuer_status": "missing",
            "supplier_gid": supplier.gid,
            "supplier_name": supplier_name,
            "poll_url": poll_url,
            "job_key": job_key,
            "result_pretty": None,
            "progress": None,
            "stalled_seconds": None,
            "document_title": import_document_title(subject, "failure", status_message),
        }

    status_message = "Wachten in de wachtrij..." if pending["status"] == "queued" else "Importeren..."
    progress = live_import_progress(job_key)
    return {
        "status": "pending",
        "status_message": status_message,
        "pgqueuer_status": pending["status"],
        "supplier_gid": supplier.gid,
        "supplier_name": supplier_name,
        "poll_url": poll_url,
        "job_key": job_key,
        "result_pretty": None,
        "progress": progress,
        "stalled_seconds": pending["stalled_seconds"],
        "document_title": import_document_title(
            subject, "pending", status_message, progress=progress, stalled_seconds=pending["stalled_seconds"]
        ),
    }


def _is_uuid(value: str) -> bool:
    """Return whether a run key can be compared with the uuid gid column."""
    try:
        uuid.UUID(value)
    except ValueError:
        return False
    return True


def _run_gids_with_events(run_gids: list[str], event_type: str) -> set[str]:
    """Return which of the given runs recorded at least one event of this type."""
    return set(
        ImporterRunEvent.where(ImporterRunEvent.run_gid.belongs(run_gids))
        .where(event_type=event_type)
        .column(ImporterRunEvent.run_gid, groupby=ImporterRunEvent.run_gid)
    )


def summarize_run(run: ImporterRun, *, has_errors: bool, has_warnings: bool) -> ImporterRunSummary:
    """Describe one run for a history table without loading its individual events."""
    payload = run.payload_json or {}

    trigger = payload.get("trigger")
    if not isinstance(trigger, str):
        trigger = None

    file_name = payload.get("file_name")
    if not isinstance(file_name, str):
        file_name = None

    return ImporterRunSummary(
        gid=run.gid,
        run_key=run.job_key or run.gid,
        started_at=run.started_at.strftime("%Y-%m-%d %H:%M:%S") if run.started_at else "",
        duration_label=format_duration(int(run.duration_ms or 0)),
        trigger=trigger,
        file_name=file_name,
        status=run_status(
            success=bool(run.success),
            error_groups=[],
            warnings=[],
            has_errors=has_errors,
            has_warnings=has_warnings,
        ),
    )


def importer_run_page(
    query: QueryBuilder[ImporterRun],
    page: int = 1,
    page_size: int = 25,
) -> ImporterRunPage:
    """Return one page of finished runs, newest first, with their display status.

    History tables only need to know whether a run had errors or warnings, so this
    uses two grouped lookups instead of loading every warning of every run.
    """
    run_count = query.count()
    page_count = max(1, -(-run_count // page_size))
    page = min(max(page, 1), page_count)

    offset = (page - 1) * page_size
    runs = query.select(orderby=~ImporterRun.started_at, limitby=(offset, offset + page_size)).collect()
    run_gids = list(runs.column("gid")) if runs else []

    error_run_gids = _run_gids_with_events(run_gids, "error") if run_gids else set()
    warning_run_gids = _run_gids_with_events(run_gids, "warning") if run_gids else set()

    return {
        "runs": [
            summarize_run(run, has_errors=run.gid in error_run_gids, has_warnings=run.gid in warning_run_gids)
            for run in runs
        ],
        "page": page,
        "page_count": page_count,
        "run_count": run_count,
    }


def get_supplier_import_run(
    supplier_gid: str,
    run_key: str,
    extras: tuple[str, ...] | None = None,
) -> SerializedImporterRun | None:
    """Load one finished import of a supplier by its job key, or by gid for runs without one.

    `extras` selects which reporting facts to load (see `_serialize_kennisnet_import_runs`),
    so each result tab only loads what it shows.
    """
    query = finished_importer_runs(supplier_gid=supplier_gid)
    if _is_uuid(run_key):
        # History links use the gid for runs without a job key, such as scheduled imports.
        query = query.where((ImporterRun.job_key == run_key) | (ImporterRun.gid == run_key))
    else:
        query = query.where(job_key=run_key)

    run = query.select(orderby=~ImporterRun.started_at, limitby=(0, 1)).first()
    if not run:
        return None

    return _serialize_kennisnet_import_run(run, extras=extras)


def format_job_result(result_json: object) -> str | None:
    """Pretty-print the queued job result for the success view."""
    if result_json in (None, "", {}):
        return None
    try:
        parsed = json.loads(result_json) if isinstance(result_json, str) else result_json
    except TypeError, ValueError:
        parsed = result_json
    if isinstance(parsed, dict | list):
        return json.dumps(parsed, indent=2, sort_keys=True)
    return str(parsed)


def build_import_error_groups(error_counts: dict[str, int]) -> list[ImportErrorGroup]:
    """Convert error counts into sorted template rows."""
    error_groups = [
        ImportErrorGroup(error_code=error_code, count=count)
        for error_code, count in sorted(error_counts.items(), key=lambda item: (-item[1], item[0]))
    ]
    return error_groups


def count_import_errors(error_rows: t.Iterable[ImporterRunEvent]) -> dict[str, int]:
    """Count error events by their metric code."""
    return dict(Counter(error_event.metric for error_event in error_rows))


def serialize_run(
    run: ImporterRun,
    count_rows: t.Iterable[ImporterRunEvent] = (),
    error_rows: t.Iterable[ImporterRunEvent] = (),
    validation_errors: t.Iterable[KennisnetValidationError] = (),
    has_errors: bool = False,
    skipped_counts: t.Iterable[SkippedImportCount] = (),
    include_warnings: bool = True,
    has_warnings: bool = False,
) -> SerializedImporterRun:
    """Convert preloaded importer-run facts into a template-friendly structure.

    With `include_warnings`, the warning relationship should be preloaded to avoid a query per run.
    Without it, `warnings` stays empty and `has_warnings` alone decides the status.
    """
    duration_ms = int(run.duration_ms or 0)

    error_counts = count_import_errors(error_rows)
    error_groups = build_import_error_groups(error_counts)

    warnings = run.warnings_json if include_warnings else []

    status = run_status(
        success=run.success,
        error_groups=error_groups,
        warnings=warnings,
        has_errors=has_errors,
        has_warnings=has_warnings,
    )

    trigger = run.payload_json.get("trigger") if run.payload_json else None
    if not isinstance(trigger, str):
        trigger = None

    return SerializedImporterRun(
        gid=run.gid,
        started_at=dutch_date(run.started_at),
        finished_at=dutch_date(run.finished_at),
        duration_ms=duration_ms,
        duration_label=format_duration(duration_ms),
        trigger=trigger,
        success=run.success,
        status=status,
        failure_message=run.failure_message if run.failure_message else None,
        warnings=warnings,
        count_groups=group_count_rows(count_rows),
        error_groups=error_groups,
        validation_errors=list(validation_errors),
        skipped_counts=list(skipped_counts),
    )


def format_duration(duration_ms: int) -> str:
    """Format a recorded duration for the importer-run interfaces."""
    total_seconds = duration_ms // 1_000
    minutes, seconds = divmod(total_seconds, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours} uur {minutes} min {seconds} sec"
    elif minutes:
        return f"{minutes} min {seconds} sec"
    else:
        return f"{seconds} sec"


def run_status(
    success: bool,
    error_groups: list[ImportErrorGroup],
    warnings: list[dict[str, object]],
    has_errors: bool = False,
    has_warnings: bool = False,
) -> RunStatus:
    """Resolve the display status for one importer run."""
    if not success:
        return {"label": "Mislukt", "badge_class": "text-bg-danger"}
    elif has_errors or error_groups or has_warnings or warnings:
        return {"label": "Onvolledig", "badge_class": "text-bg-warning"}
    else:
        return {"label": "Succes", "badge_class": "text-bg-success"}


def group_count_rows(rows: t.Iterable[ImporterRunEvent]) -> list[ImportCountGroup]:
    """Group stored count stats by subject for display."""
    groups: dict[str, ImportCountGroup] = {}
    order: list[str] = []
    for row in rows:
        group_key = f"{row.scope_type}:{row.scope_key}"
        if group_key not in groups:
            groups[group_key] = ImportCountGroup(
                count_type=row.scope_type,
                count_key=row.scope_key,
                label=row.scope_label or row.scope_key,
                metrics=[],
            )
            order.append(group_key)
        groups[group_key]["metrics"].append(
            ImportMetricValue(
                label=metric_label(row.metric),
                value=int(row.value or 0),
            ),
        )
    return [groups[group_key] for group_key in order]


def metric_label(metric: str) -> str:
    """Translate stored metric keys to a readable label."""
    return {
        "seen": "Gezien",
        "new": "Nieuw",
        "changed": "Gewijzigd",
        "unchanged": "Ongewijzigd",
        "skipped": "Overgeslagen",
        "removed": "Verwijderd",
        "issues": "Fouten",
        "invalid": "Fouten",
        "imported": "Geimporteerd",
        "attempted": "Geprobeerd",
        "uploaded": "Geüpload",
        "failed": "Mislukt",
        "known": "Bekend bij Kennisnet",
        "configured": "Geconfigureerd",
        "matched": "Komt voor in catalogus",
        "product_count": "Producten nu",
        "method_count": "Methodes nu",
    }.get(metric, metric.replace("_", " "))
