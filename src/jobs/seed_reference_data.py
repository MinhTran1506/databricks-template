"""Seed job: deterministic sample files for the reference scenarios (bundles/reference).

Writes into the reference domain's landing volume (/Volumes/<env>_reference/landing/files) what an
upstream system would deliver there: ADF copy activities, an SFTP drop, an ERP export. The data is
a small FMCG beverage business: sold-to customers, outlets (points of sale), SKUs, order lines,
shipments, price lists and promotions.

Batch 1 is the initial load. Batch 2 is the next day: corrected lines, an older change arriving
after a newer one, a delete, two changes with the same timestamp, a new column, a field the schema
does not know, and an outlet that shows up a day after its first order (a late-arriving
dimension). Integration tests (Phase 6) seed batch 1, run the pipelines, seed batch 2, run again,
and check the outcome.

Files have fixed names and an existing file is never rewritten, so a re-run changes nothing and
Auto Loader never ingests a file twice. No Spark is needed: files are written through the volume's
POSIX path. Excel is not seeded (no writer on serverless); see src/pipelines/s01_files_autoloader.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import json
import os
from collections.abc import Callable
from dataclasses import dataclass
from xml.sax.saxutils import escape, quoteattr

import pyarrow as pa
import pyarrow.parquet as pq

from dataplatform.common.logging import get_logger, log_event

_LOG = get_logger("seed_reference_data")
MAX_BATCHES = 2


@dataclass(frozen=True)
class SeedFile:
    path: str  # relative to the landing root
    batch: int
    content: bytes


# --- Order lines (s01 CSV -> s06 silver -> s07 facts) -------------------------------------------
# Source-style names on purpose: silver renames them to snake_case (dataplatform.common.naming).
ORDER_LINE_HEADER = [
    "OrderID",
    "LineNumber",
    "OutletID",
    "SKU",
    "OrderDate",
    "QuantityCases",
    "NetAmount",
    "Currency",
    "ModifiedAt",
]
_ORDER_LINES_DAY1 = [
    ["SO-1001", "1", "O001", "SKU-LAGER-24", "2026-01-05", "10", "180.00", "EUR", "2026-01-05T08:00:00Z"],
    ["SO-1001", "2", "O001", "SKU-IPA-12", "2026-01-05", "4", "62.40", "EUR", "2026-01-05T08:00:00Z"],
    ["SO-1002", "1", "O002", "SKU-LAGER-24", "2026-01-05", "25", "450.00", "EUR", "2026-01-05T09:30:00Z"],
    ["SO-1003", "1", "O003", "SKU-CIDER-6", "2026-01-05", "6", "54.00", "GBP", "2026-01-05T10:15:00Z"],
    # O005 reaches the outlet master only tomorrow: gold shows an inferred member until then.
    ["SO-1004", "1", "O005", "SKU-IPA-12", "2026-01-05", "3", "46.80", "EUR", "2026-01-05T11:00:00Z"],
    # No outlet: rule has_outlet drops it, s06 quarantines it.
    ["SO-1005", "1", "", "SKU-LAGER-24", "2026-01-05", "2", "36.00", "EUR", "2026-01-05T11:30:00Z"],
    # Zero cases: rule positive_quantity drops it.
    ["SO-1006", "1", "O002", "SKU-ZERO-24", "2026-01-05", "0", "0.00", "EUR", "2026-01-05T12:00:00Z"],
    # Unconverted currency: rule known_currency only warns.
    ["SO-1007", "1", "O004", "SKU-LAGER-24", "2026-01-05", "5", "95.00", "CHF", "2026-01-05T12:30:00Z"],
    # Not a number: Auto Loader keeps the text in _rescued_data and leaves the typed column NULL.
    ["SO-1008", "1", "O001", "SKU-CIDER-6", "2026-01-05", "five", "45.00", "EUR", "2026-01-05T13:00:00Z"],
]
_ORDER_LINES_DAY2 = [
    # Correction of a day-1 line (25 -> 20 cases): silver keeps the later version.
    ["SO-1002", "1", "O002", "SKU-LAGER-24", "2026-01-05", "20", "360.00", "EUR", "2026-01-06T07:45:00Z", ""],
    ["SO-1009", "1", "O005", "SKU-LAGER-24", "2026-01-06", "12", "216.00", "EUR", "2026-01-06T09:00:00Z", "PROMO-NY"],
    ["SO-1010", "1", "O003", "SKU-IPA-12", "2026-01-06", "8", "124.80", "GBP", "2026-01-06T10:00:00Z", ""],
    ["SO-1011", "1", "O004", "SKU-ZERO-24", "2026-01-06", "10", "120.00", "EUR", "2026-01-06T11:00:00Z", "PROMO-NY"],
]

# --- Price list (s01 JSON, schema evolution mode "rescue") ---------------------------------------
_PRICES_DAY1 = [
    {"sku": "SKU-LAGER-24", "list_price": 18.0, "currency": "EUR", "valid_from": "2026-01-01"},
    {"sku": "SKU-IPA-12", "list_price": 15.6, "currency": "EUR", "valid_from": "2026-01-01"},
    {"sku": "SKU-CIDER-6", "list_price": 9.0, "currency": "GBP", "valid_from": "2026-01-01"},
    {"sku": "SKU-ZERO-24", "list_price": 12.0, "currency": "EUR", "valid_from": "2026-01-01"},
]
# A field the schema does not know: with mode "rescue" it lands in _rescued_data, columns stay fixed.
_PRICES_DAY2 = [
    {"sku": "SKU-LAGER-24", "list_price": 18.5, "currency": "EUR", "valid_from": "2026-01-06", "discount_pct": 5},
]

# --- Shipments (s01 Parquet) ----------------------------------------------------------------------
_SHIPMENT_SCHEMA = pa.schema(
    [
        ("shipment_id", pa.string()),
        ("order_id", pa.string()),
        ("depot_id", pa.string()),
        ("shipped_at", pa.timestamp("us", tz="UTC")),
        ("cases", pa.int32()),
    ]
)
_SHIPMENTS_DAY1 = [
    ("SH-5001", "SO-1001", "D-NORTH", "2026-01-05T16:00:00+00:00", 14),
    ("SH-5002", "SO-1002", "D-NORTH", "2026-01-05T17:30:00+00:00", 25),
]
_SHIPMENTS_DAY2 = [
    ("SH-5003", "SO-1003", "D-WEST", "2026-01-06T08:00:00+00:00", 6),
    ("SH-5004", "SO-1009", "D-NORTH", "2026-01-06T15:00:00+00:00", 12),
]

# --- Promotions (s01 XML, rowTag "promotion") -------------------------------------------------------
_PROMOTIONS_DAY1 = [
    {
        "id": "PROMO-NY",
        "name": "New Year",
        "sku": "SKU-LAGER-24",
        "start": "2026-01-01",
        "end": "2026-01-31",
        "pct": "10",
    },
    {
        "id": "PROMO-ZERO",
        "name": "Dry January",
        "sku": "SKU-ZERO-24",
        "start": "2026-01-01",
        "end": "2026-01-31",
        "pct": "15",
    },
]
_PROMOTIONS_DAY2 = [
    {
        "id": "PROMO-CIDER",
        "name": "Cider Week",
        "sku": "SKU-CIDER-6",
        "start": "2026-01-12",
        "end": "2026-01-18",
        "pct": "8",
    },
]

# --- Sold-to customers: CDC feed (s05 Python AUTO CDC SCD1 + SCD2, s05b MERGE job) ---------------
_CUSTOMER_FIELDS = ("customer_id", "customer_name", "segment", "country_code", "credit_limit")


def _customer(op: str, changed_at: str, seq: int, *values) -> dict:
    record = dict(zip(_CUSTOMER_FIELDS, values, strict=False)) if values else {}
    return {**dict.fromkeys(_CUSTOMER_FIELDS), **record, "op": op, "changed_at": changed_at, "change_seq": seq}


_CUSTOMERS_DAY1 = [
    _customer("I", "2026-01-05T08:00:00Z", 1, "C001", "Horeca Wholesale North", "wholesale", "BE", 50000),
    _customer("I", "2026-01-05T08:00:00Z", 1, "C002", "City Bars Group", "key_account", "NL", 20000),
    _customer("I", "2026-01-05T08:00:00Z", 1, "C003", "Corner Shops Ltd", "retail", "GB", 5000),
    _customer("I", "2026-01-05T08:00:00Z", 1, "C004", "Festival Events", "events", "BE", 10000),
    _customer("U", "2026-01-05T12:00:00Z", 1, "C002", "City Bars Group", "key_account", "NL", 25000),
    _customer("U", "2026-01-05T15:00:00Z", 1, "C001", "Horeca Wholesale North", "wholesale", "BE", 60000),
]
_CUSTOMERS_DAY2 = [
    # Older than the 15:00 change already applied: sequencing must ignore it.
    _customer("U", "2026-01-05T10:00:00Z", 1, "C001", "Horeca Wholesale North", "wholesale", "BE", 55000),
    {**_customer("D", "2026-01-06T09:00:00Z", 1), "customer_id": "C003"},
    # Same timestamp: change_seq orders them, so credit_limit 12000 wins.
    _customer("U", "2026-01-06T09:30:00Z", 1, "C004", "Festival Events", "key_account", "BE", 10000),
    _customer("U", "2026-01-06T09:30:00Z", 2, "C004", "Festival Events", "key_account", "BE", 12000),
    _customer("I", "2026-01-06T10:00:00Z", 1, "C005", "Airport Retail", "travel_retail", "NL", 15000),
]

# --- Outlets (ship-to, points of sale): CDC feed (s05 SQL AUTO CDC SCD2 -> s07 dim_outlet) --------
_OUTLET_FIELDS = ("outlet_id", "outlet_name", "channel", "country_code", "customer_id")


def _outlet(op: str, changed_at: str, *values) -> dict:
    return {**dict(zip(_OUTLET_FIELDS, values, strict=True)), "op": op, "changed_at": changed_at}


_OUTLETS_DAY1 = [
    _outlet("I", "2026-01-02T08:00:00Z", "O001", "The Anchor", "on_trade", "BE", "C001"),
    _outlet("I", "2026-01-02T08:00:00Z", "O002", "Cafe Central", "on_trade", "NL", "C002"),
    _outlet("I", "2026-01-02T08:00:00Z", "O003", "QuickMart Leeds", "off_trade", "GB", "C003"),
    _outlet("I", "2026-01-02T08:00:00Z", "O004", "Festival Bar Tent", "on_trade", "BE", "C004"),
]
_OUTLETS_DAY2 = [
    _outlet("U", "2026-01-06T08:00:00Z", "O003", "QuickMart Leeds", "e_commerce", "GB", "C003"),  # new SCD2 version
    _outlet("I", "2026-01-06T08:00:00Z", "O005", "Harbour Club", "on_trade", "BE", "C001"),  # late dimension
]

# --- Product master: daily full snapshots (s05 AUTO CDC FROM SNAPSHOT -> s07 dim_product) ---------
_PRODUCT_SCHEMA = pa.schema(
    [
        ("sku", pa.string()),
        ("product_name", pa.string()),
        ("brand", pa.string()),
        ("category", pa.string()),
        ("pack", pa.string()),
        ("pack_volume_l", pa.float64()),
        ("abv_percent", pa.float64()),
    ]
)
_PRODUCTS = {
    "SKU-LAGER-24": ("Golden Lager 24x33cl", "Golden", "lager", "24x33cl", 7.92, 5.0),
    "SKU-IPA-12": ("Hop Trail IPA 12x44cl", "Hop Trail", "ipa", "12x44cl", 5.28, 6.2),
    "SKU-CIDER-6": ("Orchard Cider 6x50cl", "Orchard", "cider", "6x50cl", 3.0, 4.5),
    "SKU-ZERO-24": ("Golden 0.0 24x33cl", "Golden", "non_alcoholic", "24x33cl", 7.92, 0.0),
    "SKU-STOUT-12": ("Night Stout 12x33cl", "Night", "stout", "12x33cl", 3.96, 4.8),
}
_SNAPSHOT_DAY1 = [(sku, *values) for sku, values in _PRODUCTS.items()]
# Next day: IPA reformulated (ABV 6.0), stout delisted (gone from the snapshot), radler launched.
_SNAPSHOT_DAY2 = [
    (sku, *((*values[:-1], 6.0) if sku == "SKU-IPA-12" else values))
    for sku, values in _PRODUCTS.items()
    if sku != "SKU-STOUT-12"
] + [("SKU-RADLER-24", "Golden Radler 24x33cl", "Golden", "radler", "24x33cl", 7.92, 2.0)]

# --- Metadata-driven sources (s08: src/config/sources/outlets.yml and products.yml) ---------------
_S08_OUTLET_HEADER = ["outlet_id", "outlet_name", "channel", "country_code", "modified_at"]
_S08_OUTLETS_DAY1 = [
    ["O001", "The Anchor", "on_trade", "BE", "2026-01-02T08:00:00Z"],
    ["O002", "Cafe Central", "on_trade", "NL", "2026-01-02T08:00:00Z"],
    ["O003", "QuickMart Leeds", "off_trade", "GB", "2026-01-02T08:00:00Z"],
    ["O004", "Festival Bar Tent", "pop_up", "BE", "2026-01-02T08:00:00Z"],  # unknown channel: warn
    ["O009", "Border Kiosk", "off_trade", "BEL", "2026-01-02T08:00:00Z"],  # not ISO alpha-2: dropped
]
_S08_OUTLETS_DAY2 = [
    ["O002", "Café Central", "on_trade", "NL", "2026-01-06T08:00:00Z"],  # rename: no new version (except list)
    ["O003", "QuickMart Leeds", "e_commerce", "GB", "2026-01-06T08:00:00Z"],  # channel change: new version
    ["O005", "Harbour Club", "on_trade", "BE", "2026-01-06T08:00:00Z"],
]
_S08_PRODUCTS_DAY1 = [
    {
        "sku": "SKU-LAGER-24",
        "product_name": "Golden Lager",
        "pack_volume_l": 7.92,
        "abv_percent": 5.0,
        "changed_at": "2026-01-02T08:00:00Z",
    },
    {
        "sku": "SKU-IPA-12",
        "product_name": "Hop Trail IPA",
        "pack_volume_l": 5.28,
        "abv_percent": 6.2,
        "changed_at": "2026-01-02T08:00:00Z",
    },
    {
        "sku": "SKU-BROKEN",
        "product_name": "Data entry test",
        "pack_volume_l": 0,
        "abv_percent": 4.0,
        "changed_at": "2026-01-02T08:00:00Z",
    },
]
_S08_PRODUCTS_DAY2 = [
    {
        "sku": "SKU-IPA-12",
        "product_name": "Hop Trail IPA",
        "pack_volume_l": 5.28,
        "abv_percent": 6.0,
        "changed_at": "2026-01-06T08:00:00Z",
    },
]


# --- Rendering ------------------------------------------------------------------------------------
def _csv(header: list[str], rows: list[list[str]], delimiter: str = ";") -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=delimiter, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8")


def _json_lines(records: list[dict]) -> bytes:
    return "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records).encode("utf-8")


def _parquet(schema: pa.Schema, rows: list[tuple]) -> bytes:
    columns = list(zip(*rows, strict=True))
    arrays = []
    for field, values in zip(schema, columns, strict=True):
        typed = [_timestamp(v) for v in values] if pa.types.is_timestamp(field.type) else values
        arrays.append(pa.array(typed, type=field.type))
    buffer = io.BytesIO()
    pq.write_table(pa.Table.from_arrays(arrays, schema=schema), buffer)
    return buffer.getvalue()


def _timestamp(text: str) -> dt.datetime:
    return dt.datetime.fromisoformat(text)


def _promotions_xml(promotions: list[dict]) -> bytes:
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', "<promotions>"]
    for p in promotions:
        lines += [
            f"  <promotion id={quoteattr(p['id'])}>",
            f"    <name>{escape(p['name'])}</name>",
            f"    <sku>{escape(p['sku'])}</sku>",
            f"    <start_date>{p['start']}</start_date>",
            f"    <end_date>{p['end']}</end_date>",
            f"    <discount_pct>{p['pct']}</discount_pct>",
            "  </promotion>",
        ]
    lines.append("</promotions>")
    return ("\n".join(lines) + "\n").encode("utf-8")


_FILES: list[tuple[str, int, Callable[[], bytes]]] = [
    ("s01/order_lines_csv/order_lines_20260105.csv", 1, lambda: _csv(ORDER_LINE_HEADER, _ORDER_LINES_DAY1)),
    (
        "s01/order_lines_csv/order_lines_20260106.csv",
        2,
        lambda: _csv([*ORDER_LINE_HEADER, "PromotionCode"], _ORDER_LINES_DAY2),
    ),
    ("s01/price_list_json/price_list_20260105.json", 1, lambda: _json_lines(_PRICES_DAY1)),
    ("s01/price_list_json/price_list_20260106.json", 2, lambda: _json_lines(_PRICES_DAY2)),
    ("s01/shipments_parquet/shipments_20260105.parquet", 1, lambda: _parquet(_SHIPMENT_SCHEMA, _SHIPMENTS_DAY1)),
    ("s01/shipments_parquet/shipments_20260106.parquet", 2, lambda: _parquet(_SHIPMENT_SCHEMA, _SHIPMENTS_DAY2)),
    ("s01/promotions_xml/promotions_20260105.xml", 1, lambda: _promotions_xml(_PROMOTIONS_DAY1)),
    ("s01/promotions_xml/promotions_20260106.xml", 2, lambda: _promotions_xml(_PROMOTIONS_DAY2)),
    ("s05/customer_changes/customer_changes_20260105.json", 1, lambda: _json_lines(_CUSTOMERS_DAY1)),
    ("s05/customer_changes/customer_changes_20260106.json", 2, lambda: _json_lines(_CUSTOMERS_DAY2)),
    ("s05/outlet_changes/outlet_changes_20260105.json", 1, lambda: _json_lines(_OUTLETS_DAY1)),
    ("s05/outlet_changes/outlet_changes_20260106.json", 2, lambda: _json_lines(_OUTLETS_DAY2)),
    (
        "s05/product_snapshots/snapshot_date=2026-01-05/products.parquet",
        1,
        lambda: _parquet(_PRODUCT_SCHEMA, _SNAPSHOT_DAY1),
    ),
    (
        "s05/product_snapshots/snapshot_date=2026-01-06/products.parquet",
        2,
        lambda: _parquet(_PRODUCT_SCHEMA, _SNAPSHOT_DAY2),
    ),
    ("s08/crm/outlets/outlets_20260105.csv", 1, lambda: _csv(_S08_OUTLET_HEADER, _S08_OUTLETS_DAY1)),
    ("s08/crm/outlets/outlets_20260106.csv", 2, lambda: _csv(_S08_OUTLET_HEADER, _S08_OUTLETS_DAY2)),
    # products.yml reads multiLine JSON: one array per file.
    ("s08/erp/products/products_20260105.json", 1, lambda: json.dumps(_S08_PRODUCTS_DAY1, indent=2).encode()),
    ("s08/erp/products/products_20260106.json", 2, lambda: json.dumps(_S08_PRODUCTS_DAY2, indent=2).encode()),
]


def seed_files(batches: int) -> list[SeedFile]:
    """Every file of batches 1..`batches`, in a fixed order with fixed content."""
    if not 1 <= batches <= MAX_BATCHES:
        raise ValueError(f"batches must be between 1 and {MAX_BATCHES}, got {batches}")
    return [SeedFile(path, batch, render()) for path, batch, render in _FILES if batch <= batches]


def write_files(landing_root: str, files: list[SeedFile]) -> list[str]:
    """Write the files that do not exist yet; return their relative paths.

    Never rewriting is what makes the seed safe to re-run: Auto Loader treats a rewritten file as
    new (and would ingest it twice), and downstream results would no longer be deterministic.
    """
    written = []
    for seed_file in files:
        target = os.path.join(landing_root, *seed_file.path.split("/"))
        if os.path.exists(target):
            continue
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "xb") as handle:  # "x": fail rather than overwrite if another run won the race
            handle.write(seed_file.content)
        written.append(seed_file.path)
    return written


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--landing-root", required=True, help="e.g. /Volumes/dev_reference/landing/files")
    parser.add_argument("--batches", type=int, default=MAX_BATCHES, help="seed batches 1..N (default: all)")
    args = parser.parse_args(argv)

    written = write_files(args.landing_root, seed_files(args.batches))
    log_event(_LOG, "seed_done", landing_root=args.landing_root, batches=args.batches, files_written=len(written))


if __name__ == "__main__":
    main()
