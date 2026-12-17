"""Historical sales import (B037 / T024): dry run and controlled execution.

Dry run (`prepare`): reads the workbooks, parses and plans. No database access at all.

Execution (`execute`), only with the digest of the reviewed plan:
1. Batch row (status `running`), source files (by content hash).
2. Staging: every worksheet row is stored once (`source_row`, unique per file/sheet/row) with its
   exact cell texts, parsed values, issues and the plan's decision. Re-running never duplicates.
3. Customers, one short transaction per phone group: `crm.resolve_historical_customer` (the B036
   phone resolution; existing customers reused unchanged), then the group's sales (unique per
   content key: a sale already imported is never inserted twice), then the purchase lifecycle
   from confirmed paid sales (`crm.record_historical_purchase`, forward only). A business-rule
   error in one group puts that group's rows in review and the import continues.
4. Reconciliation lines per file and for the batch, computed from the database rows.

Side effects: none outside the two schemas. Nothing here sends messages, calls providers, changes
stock or creates live orders; the module has no signals and no outbound integrations.
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone

from apps.core.errors import Conflict, DomainError
from apps.crm import services as crm_services
from apps.sales_history import vocabulary as v
from apps.sales_history.models import ImportBatch, ReconciliationLine, Sale, SourceFile, SourceRow
from apps.sales_history.parsing import (
    PARSER_VERSION,
    SourceRecord,
    file_sha256,
    parse_workbook,
    workbook_period,
)
from apps.sales_history.planning import (
    MONEY_FIELDS,
    PLAN_VERSION,
    CustomerGroup,
    Decision,
    Plan,
    build_plan,
    money_totals,
    statistics,
)
from apps.sales_history.xlsx import read_workbook

logger = logging.getLogger(__name__)
ACTOR_IMPORT = "system:sales_history_import"


class PlanMismatch(Conflict):
    code = "plan_digest_mismatch"
    default_message = "The source files or rules changed since the reviewed dry run."


@dataclass(frozen=True)
class SourceFileInfo:
    path: Path
    name: str
    sha256: str
    size_bytes: int
    sheet_names: tuple[str, ...]


@dataclass
class Prepared:
    files: list[SourceFileInfo]
    plan: Plan
    control_totals: dict[str, list[tuple[str, str, Decimal]]]  # file → [(cell, formula, value)]


EXCLUDED_NAME_PREFIXES = ("~$", ".")  # Excel lock files, hidden files


def discover(directory: Path) -> tuple[list[Path], list[dict]]:
    """Business workbooks under `directory` (recursively) and the files left out, with why.

    Only .xlsx workbooks are read. Lock/hidden files are skipped, and a byte-identical copy of a
    workbook already in the manifest is listed as a duplicate copy (content hash), not parsed."""
    chosen: list[Path] = []
    excluded: list[dict] = []
    seen: dict[str, Path] = {}
    for path in sorted(p for p in directory.rglob("*") if p.is_file()):
        relative = str(path.relative_to(directory))
        if path.name.startswith(EXCLUDED_NAME_PREFIXES):
            excluded.append({"file": relative, "reason": "temporary_or_hidden"})
        elif path.suffix.lower() != ".xlsx":
            excluded.append({"file": relative, "reason": "not_an_xlsx_workbook"})
        else:
            digest = file_sha256(path)
            if digest in seen:
                excluded.append(
                    {"file": relative, "reason": "duplicate_copy", "same_as": seen[digest].name}
                )
            else:
                seen[digest] = path
                chosen.append(path)
    return chosen, excluded


def source_paths(directory: Path) -> list[Path]:
    return discover(directory)[0]


def prepare(directory: Path, *, country_policy: str) -> Prepared:
    """Dry run: parse every workbook and plan the import. Reads files only."""
    if country_policy not in v.COUNTRY_POLICIES:
        raise DomainError(
            code="invalid_choice", fields={"country_policy": list(v.COUNTRY_POLICIES)}
        )
    records: list[SourceRecord] = []
    files: list[SourceFileInfo] = []
    controls: dict[str, list] = {}
    for path in source_paths(directory):
        parsed = parse_workbook(path, country_policy=country_policy)
        records.extend(parsed)
        sheets = read_workbook(path)
        files.append(
            SourceFileInfo(
                path=path,
                name=path.name,
                sha256=parsed[0].workbook_sha256 if parsed else "",
                size_bytes=path.stat().st_size,
                sheet_names=tuple(s.name for s in sheets),
            )
        )
        controls[path.name] = [
            (cell.ref, cell.formula, cell.value)
            for sheet in sheets
            for cells in sheet.rows.values()
            for cell in cells.values()
            if cell.formula and cell.formula.strip().lower().startswith("sum") and cell.kind == "n"
        ]
    return Prepared(
        files=files,
        plan=build_plan(records, country_policy=country_policy),
        control_totals=controls,
    )


def _jsonable(values: dict) -> dict:
    out = {}
    for key, value in values.items():
        if isinstance(value, Decimal):
            out[key] = str(value)
        elif isinstance(value, date):
            out[key] = value.isoformat()
        else:
            out[key] = value
    return out


def _date_interpretation(issues: list[str]) -> str:
    for issue in issues:
        if issue == "date_day_month_swap_corrected" or issue.startswith("date_from_text_"):
            return issue
    return ""


def _sale_from(decision: Decision, customer_id, batch: ImportBatch, source_row: SourceRow) -> Sale:
    values = decision.record.values
    return Sale(
        customer_id=customer_id,
        source_row=source_row,
        batch=batch,
        dedup_key=decision.dedup_key,
        invoice_number=values.get("invoice_number", "")[:50],
        sale_date=values.get("sale_date"),
        date_as_recorded=values.get("date_as_recorded"),
        date_text=values.get("date_text", "")[:100],
        date_interpretation=_date_interpretation(decision.record.issues),
        customer_name_snapshot=values.get("customer_name", "")[:200],
        phone_original=values.get("phone_original", "")[:32],
        phone_e164=values["phone_e164"],
        address_snapshot=values.get("address", "")[:1000],
        items_description=values.get("notes", "")[:2000],
        total_amount=values.get("total_amount"),
        deduction_amount=values.get("deduction_amount"),
        net_amount=values.get("net_amount"),
        net_entry=("formula" if values.get("net_formula") else "typed")
        if values.get("net_amount") is not None
        else "",
        cost_amount=values.get("cost_amount"),
        payment_method_original=values.get("payment_method_original", "")[:100],
        payment_method_code=values.get("payment_method_code", ""),
        payment_status_original=values.get("payment_status_original", "")[:50],
        payment_status=values.get("payment_status", v.STATUS_UNKNOWN),
        collection_details=values.get("collection_or_waybill", "")[:200],
        shipping_method_original=values.get("shipping_method_original", "")[:100],
        shipping_method_code=values.get("shipping_method_code", ""),
        waybill_number=values.get("waybill", "")[:100],
        shipping_or_commission_flag=values.get("shipping_or_commission_flag"),
        sequence_label=values.get("sequence", "")[:20],
        issues=list(decision.record.issues),
        source_layout=decision.record.layout,
        source_page_reference=values.get("source_reference", "")[:200],
    )


def _stage_rows(
    batch: ImportBatch, prepared: Prepared, files: dict[str, SourceFile]
) -> dict[str, SourceRow]:
    """Store every source row once; return reference → row. Imported rows are never re-decided."""
    rows: dict[str, SourceRow] = {}
    for info in prepared.files:
        source_file = files[info.sha256]
        decisions = [d for d in prepared.plan.decisions if d.record.workbook_sha256 == info.sha256]
        with transaction.atomic():
            SourceRow.objects.bulk_create(
                [
                    SourceRow(
                        source_file=source_file,
                        sheet_name=d.record.sheet,
                        row_number=d.record.row_number,
                        layout=d.record.layout,
                        row_kind=d.record.kind,
                        raw_cells=d.record.raw,
                        parsed_values=_jsonable(d.record.values),
                        issues=list(d.record.issues),
                        dedup_key=d.dedup_key,
                        last_batch=batch,
                    )
                    for d in decisions
                ],
                ignore_conflicts=True,  # rows staged by an earlier run stay as they are
            )
            existing = {
                (r.sheet_name, r.row_number): r
                for r in SourceRow.objects.select_for_update().filter(source_file=source_file)
            }
            for d in decisions:
                row = existing[(d.record.sheet, d.record.row_number)]
                rows[d.record.reference] = row
                if row.resolution == v.RES_IMPORTED or d.resolution in (
                    v.RES_PENDING,
                    v.RES_DUPLICATE,
                ):
                    continue  # pending rows are decided per customer group; duplicates below
                row.resolution, row.resolution_reason, row.last_batch = (
                    d.resolution,
                    d.reason,
                    batch,
                )
                row.save(
                    update_fields=["resolution", "resolution_reason", "last_batch", "updated_at"]
                )
    # Duplicates last: the first occurrence may be in a file staged after the duplicate's file.
    with transaction.atomic():
        for d in prepared.plan.decisions:
            if d.resolution != v.RES_DUPLICATE:
                continue
            row = rows[d.record.reference]
            if row.resolution != v.RES_IMPORTED:
                row.resolution, row.resolution_reason = v.RES_DUPLICATE, d.reason
                row.duplicate_of = rows[d.duplicate_of]
                row.last_batch = batch
                row.save()
    return rows


def _import_group(
    group: CustomerGroup, batch: ImportBatch, rows: dict[str, SourceRow], counters: Counter
) -> None:
    first = group.importable[0]
    with transaction.atomic():
        resolution = crm_services.resolve_historical_customer(
            phone=group.phone_e164,
            full_name=group.creation_name,
            customer_type=group.customer_type,
            source_reference=f"sales_history:{first.record.reference}"[:200],
            actor=None,
        )
        counters["customers_created" if resolution.created else "customers_reused"] += 1
        for decision in group.importable:
            row = SourceRow.objects.select_for_update().get(pk=rows[decision.record.reference].pk)
            if row.resolution == v.RES_IMPORTED:
                counters["already_imported"] += 1
                continue
            existing = (
                Sale.objects.filter(dedup_key=decision.dedup_key)
                .select_related("source_row")
                .first()
            )
            if existing is not None:  # same sale from another file or an earlier run
                row.resolution, row.resolution_reason = (
                    v.RES_DUPLICATE,
                    "same_content_already_imported",
                )
                row.duplicate_of = existing.source_row
                counters["duplicates_prevented"] += 1
            else:
                try:
                    with transaction.atomic():
                        _sale_from(decision, resolution.customer_id, batch, row).save(
                            force_insert=True
                        )
                except IntegrityError:  # a concurrent run imported the same content first
                    existing = Sale.objects.get(dedup_key=decision.dedup_key)
                    row.resolution, row.resolution_reason = (
                        v.RES_DUPLICATE,
                        "same_content_already_imported",
                    )
                    row.duplicate_of = existing.source_row
                    counters["duplicates_prevented"] += 1
                else:
                    row.resolution, row.resolution_reason = v.RES_IMPORTED, ""
                    counters["sales_imported"] += 1
            row.customer_id = resolution.customer_id
            row.last_batch = batch
            row.save()
        paid = Sale.objects.filter(
            customer_id=resolution.customer_id,
            payment_status=v.STATUS_PAID,
            total_amount__gt=0,
        ).count()
        if paid:
            stage = crm_services.record_historical_purchase(
                resolution.customer_id,
                paid_purchases=paid,
                evidence_reference=f"sales_history:batch:{batch.pk}:paid_sales:{paid}",
            )
            counters[f"lifecycle_{stage}"] += 1


def _mark_group_for_review(
    group: CustomerGroup, batch: ImportBatch, rows: dict[str, SourceRow], code: str
) -> None:
    with transaction.atomic():
        for decision in group.importable:
            row = SourceRow.objects.select_for_update().get(pk=rows[decision.record.reference].pk)
            if row.resolution != v.RES_IMPORTED:
                row.resolution, row.resolution_reason = (
                    v.RES_NEEDS_REVIEW,
                    f"import_error:{code}"[:50],
                )
                row.last_batch = batch
                row.save()


def _reconcile(
    batch: ImportBatch, prepared: Prepared, files: dict[str, SourceFile]
) -> list[ReconciliationLine]:
    lines = []
    grand = {
        m: dict(source=Decimal(0), imported=Decimal(0), review=Decimal(0), duplicate=Decimal(0))
        for m in MONEY_FIELDS
    }
    for info in prepared.files:
        source_file = files[info.sha256]
        money_rows = SourceRow.objects.filter(
            source_file=source_file, row_kind__in=(v.ROW_TRANSACTION, v.ROW_AMOUNT_WITHOUT_CUSTOMER)
        )
        decisions = [
            d
            for d in prepared.plan.decisions
            if d.record.workbook_sha256 == info.sha256
            and d.record.kind in (v.ROW_TRANSACTION, v.ROW_AMOUNT_WITHOUT_CUSTOMER)
        ]
        source = money_totals(decisions)
        imported = Sale.objects.filter(source_row__source_file=source_file).aggregate(
            **{m: Sum(m) for m in MONEY_FIELDS}
        )
        review_refs = set(
            money_rows.filter(resolution=v.RES_NEEDS_REVIEW).values_list("row_number", flat=True)
        )
        dup_refs = set(
            money_rows.filter(resolution=v.RES_DUPLICATE).values_list("row_number", flat=True)
        )
        review = money_totals([d for d in decisions if d.record.row_number in review_refs])
        duplicate = money_totals([d for d in decisions if d.record.row_number in dup_refs])
        controls = prepared.control_totals.get(info.name, [])
        for metric in MONEY_FIELDS:
            imp = imported[metric] or Decimal(0)
            diff = source[metric] - imp - review[metric] - duplicate[metric]
            lines.append(
                ReconciliationLine(
                    batch=batch,
                    source_file=source_file,
                    metric=metric,
                    source_value=source[metric],
                    imported_value=imp,
                    needs_review_value=review[metric],
                    duplicate_value=duplicate[metric],
                    difference=diff,
                    control_formula="; ".join(f"{ref}={formula}" for ref, formula, _ in controls)[
                        :200
                    ],
                    explanation=""
                    if diff == 0
                    else "Rows not yet decided (see source_row.resolution).",
                )
            )
            for key, amount in (
                ("source", source[metric]),
                ("imported", imp),
                ("review", review[metric]),
                ("duplicate", duplicate[metric]),
            ):
                grand[metric][key] += amount
    for metric, g in grand.items():
        diff = g["source"] - g["imported"] - g["review"] - g["duplicate"]
        lines.append(
            ReconciliationLine(
                batch=batch,
                source_file=None,
                metric=metric,
                source_value=g["source"],
                imported_value=g["imported"],
                needs_review_value=g["review"],
                duplicate_value=g["duplicate"],
                difference=diff,
                explanation=""
                if diff == 0
                else "Rows not yet decided (see source_row.resolution).",
            )
        )
    ReconciliationLine.objects.bulk_create(lines)
    return lines


def execute(
    prepared: Prepared,
    *,
    label: str,
    expected_digest: str,
    progress: Callable[[str], None] = lambda message: None,
) -> ImportBatch:
    """Apply a reviewed plan. Idempotent: running it again creates no duplicate customers, rows
    or sales (unique keys are the final arbiter) and only completes what is missing."""
    plan = prepared.plan
    if plan.digest != expected_digest:
        raise PlanMismatch()
    batch = ImportBatch.objects.create(
        label=label[:100],
        status=v.BATCH_RUNNING,
        country_policy=plan.country_policy,
        parser_version=PARSER_VERSION,
        plan_version=PLAN_VERSION,
        plan_digest=plan.digest,
        manifest=[
            {"file_name": f.name, "sha256": f.sha256, "size_bytes": f.size_bytes}
            for f in prepared.files
        ],
        actor_reference=ACTOR_IMPORT,
        started_at=timezone.now(),
    )
    counters: Counter = Counter(
        customers_created=0,
        customers_reused=0,
        sales_imported=0,
        already_imported=0,
        duplicates_prevented=0,
        groups_sent_to_review=0,
    )
    try:
        files: dict[str, SourceFile] = {}
        for info in prepared.files:
            period = workbook_period(info.name)
            files[info.sha256], _ = SourceFile.objects.get_or_create(
                sha256=info.sha256,
                defaults={
                    "file_name": info.name,
                    "size_bytes": info.size_bytes,
                    "sheet_names": list(info.sheet_names),
                    "period_year": period[0] if period else None,
                    "period_month": period[1] if period else None,
                    "first_batch": batch,
                },
            )
        rows = _stage_rows(batch, prepared, files)
        progress(f"staged {len(rows)} source rows")
        groups = [
            g for g in plan.groups.values() if g.importable and not g.conflict and g.creation_name
        ]
        for index, group in enumerate(sorted(groups, key=lambda g: g.phone_e164), start=1):
            try:
                _import_group(group, batch, rows, counters)
            except DomainError as exc:  # a business rule refused this group: review, continue
                logger.warning("Historical import group sent to review: %s", exc.code)
                _mark_group_for_review(group, batch, rows, exc.code)
                counters["groups_sent_to_review"] += 1
            if index % 50 == 0 or index == len(groups):
                progress(f"customers processed {index}/{len(groups)}")
        _reconcile(batch, prepared, files)
        batch.statistics = {**statistics(plan), "execution": dict(counters)}
        batch.status = v.BATCH_COMPLETED
    except Exception:
        batch.status = v.BATCH_FAILED
        batch.error_code = "unexpected_error"
        batch.statistics = {"execution": dict(counters)}
        raise
    finally:
        batch.finished_at = timezone.now()
        batch.save(update_fields=["status", "error_code", "statistics", "finished_at"])
    return batch
