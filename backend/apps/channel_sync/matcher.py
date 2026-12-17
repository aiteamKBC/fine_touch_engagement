# ruff: noqa: E501
"""Product identity suggestions between the two channel catalogues (B040 D11/D15; T028; master
model §3.4). Suggestions only: a `proposed` master product with two `suggested` links that staff
confirm or reject. Never confirms, merges or changes channel values; never blocks the import.

Signals (structured, from the Phase 2 evidence, central-crm-master-model.md §3.4):
- the Kent WNL collection name appears in the Kent Fine Touch Arabic title;
- set / single piece agree; the finish colour and the piece count agree where stated;
- a shared, non-generic image file name.
A pair is suggested only when it is the single strong candidate in both directions.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter, defaultdict

from django.db import connection, transaction

from apps.crm import review_services
from apps.crm import vocabulary as cv
from apps.crm.models import ChannelProductLink, MasterProduct

KFT, WNL = cv.SOURCE_KENT_FINE_TOUCH, cv.SOURCE_KENT_WNL


def norm(text: str | None) -> str:
    s = unicodedata.normalize("NFKC", text or "").lower()
    s = re.sub(r"[ً-ْـ]", "", s)
    s = s.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ة", "ه").replace("ى", "ي")
    s = re.sub(r"[^\w\s]", " ", s)
    return " ".join(s.split())


def image_base(url: str | None) -> str:
    u = (url or "").split("?")[0].rsplit("/", 1)[-1].lower()
    u = re.sub(r"_[0-9a-f]{8}-[0-9a-f-]{27,}", "", u)
    u = re.sub(r"_[a-z0-9]{7}(?=\.)", "", u)
    return re.sub(r"\.(jpg|jpeg|png|webp)$", "", u)


_GENERIC = re.compile(r"(img|image|photo|untitled|\d+)[-_ ]?\d*")


def _rows(sql: str) -> list[dict]:
    with connection.cursor() as cur:
        cur.execute(sql)
        cols = [c.name for c in cur.description]
        return [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]


def _load():
    kft = _rows(
        "SELECT id, title_ar, title_en FROM src_kent_fine_touch.product "
        "WHERE sync_deleted_at IS NULL AND deleted_at IS NULL"
    )
    wnl = _rows(
        "SELECT p.id::text AS id, p.name_ar, p.name_en, p.name, coalesce(p.is_full_set, false) AS is_set,"
        " p.piece_count, c.name_ar AS coll_ar, f.name_ar AS fin_ar"
        " FROM src_kent_wnl.product p"
        " LEFT JOIN src_kent_wnl.collection c ON c.id = p.collection_id AND c.sync_deleted_at IS NULL"
        " LEFT JOIN src_kent_wnl.finish f ON f.id = p.default_finish_id AND f.sync_deleted_at IS NULL"
        " WHERE p.sync_deleted_at IS NULL"
    )
    kimg = _rows(
        "SELECT product_id AS pid, url FROM src_kent_fine_touch.product_image WHERE sync_deleted_at IS NULL"
    )
    wimg = _rows(
        "SELECT product_id::text AS pid, coalesce(image, image_url) AS url FROM src_kent_wnl.product_image"
        " WHERE sync_deleted_at IS NULL"
    )
    return kft, wnl, kimg, wimg


def candidate_pairs() -> list[tuple[str, dict, float, list[str]]]:
    """(Kent Fine Touch product id, Kent WNL row, score, signals) for unambiguous pairs."""
    kft, wnl, kimg, wimg = _load()
    collections = sorted({norm(w["coll_ar"]) for w in wnl if w["coll_ar"]}, key=len, reverse=True)
    finishes = sorted({norm(w["fin_ar"]) for w in wnl if w["fin_ar"]}, key=len, reverse=True)
    by_collection = defaultdict(list)
    for w in wnl:
        by_collection[norm(w["coll_ar"])].append(w)
    wbase = defaultdict(set)
    for r in wimg:
        b = image_base(r["url"])
        if b and not _GENERIC.fullmatch(b):
            wbase[b].add(r["pid"])
    shared = defaultdict(set)
    for r in kimg:
        b = image_base(r["url"])
        for wid in wbase.get(b, ()):
            shared[r["pid"]].add(wid)

    proposals = {}
    claims = Counter()
    for p in kft:
        title = norm(p["title_ar"])
        coll = next((c for c in collections if c and c in title), None)
        if not coll:
            continue
        fin = next((f for f in finishes if f and f in title), None)
        m = re.search(r"(\d+)\s*(قطعه|قطع)", title)
        pieces = int(m.group(1)) if m else None
        is_set = "طقم" in title
        strong = [
            w
            for w in by_collection[coll]
            if bool(w["is_set"]) == is_set
            and (fin is None or norm(w["fin_ar"]) == fin)
            and (pieces is None or w["piece_count"] == pieces)
        ]
        image_hits = [w for w in strong if w["id"] in shared.get(p["id"], set())]
        if len(image_hits) == 1:
            choice, score = image_hits[0], 0.9
            signals = ["collection", "set_type", "finish", "piece_count", "shared_image"]
        elif len(strong) == 1 and fin and (pieces or not is_set):
            choice, score = strong[0], 0.75
            signals = ["collection", "set_type", "finish", *(["piece_count"] if pieces else [])]
        else:
            continue
        proposals[p["id"]] = (choice, score, signals, p)
        claims[choice["id"]] += 1
    return [
        (pid, w, score, signals)
        for pid, (w, score, signals, _p) in proposals.items()
        if claims[w["id"]] == 1  # single candidate in both directions
    ]


def suggest() -> Counter:
    """Create suggestions for new unambiguous pairs. Idempotent."""
    outcome: Counter = Counter()
    busy = set(
        ChannelProductLink.objects.filter(
            link_status__in=(cv.LINK_SUGGESTED, cv.LINK_CONFIRMED), source_variant_pk=""
        ).values_list("channel_id", "source_product_pk")
    )
    rejected_masters = set(
        ChannelProductLink.objects.filter(link_status=cv.LINK_REJECTED).values_list(
            "master_product_id", flat=True
        )
    )
    rejected_pairs = set()
    if rejected_masters:
        links = ChannelProductLink.objects.filter(master_product_id__in=rejected_masters)
        by_master = defaultdict(dict)
        for link in links:
            by_master[link.master_product_id][link.channel_id] = link.source_product_pk
        rejected_pairs = {(m.get(KFT), m.get(WNL)) for m in by_master.values()}
    titles = {
        r["id"]: r
        for r in _rows(
            "SELECT id, title_ar, title_en FROM src_kent_fine_touch.product WHERE sync_deleted_at IS NULL"
        )
    }
    for kft_id, w, score, signals in candidate_pairs():
        if (KFT, kft_id) in busy or (WNL, w["id"]) in busy or (kft_id, w["id"]) in rejected_pairs:
            outcome["skipped"] += 1
            continue
        k = titles.get(kft_id, {})
        with transaction.atomic():
            master = MasterProduct.objects.create(
                kind="set" if w["is_set"] else "item",
                name_ar=(w["name_ar"] or k.get("title_ar") or "")[:300],
                name_en=(w["name_en"] or k.get("title_en") or w["name"] or "")[:300],
                status=cv.MASTER_PROPOSED,
                created_by_reference="system:matcher",
            )
            evidence = {"signals": signals}
            review_services.suggest_link(
                master, channel=WNL, product_pk=w["id"], score=score, evidence=evidence
            )
            review_services.suggest_link(
                master, channel=KFT, product_pk=kft_id, score=score, evidence=evidence
            )
        busy.update({(KFT, kft_id), (WNL, w["id"])})
        outcome["suggested"] += 1
    return outcome
