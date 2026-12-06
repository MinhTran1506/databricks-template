"""src/jobs/seed_reference_data.py: deterministic landing files for the reference scenarios."""

from __future__ import annotations

import csv
import io
import json
import xml.etree.ElementTree as ET

import pyarrow.parquet as pq
import pytest


@pytest.fixture(scope="module")
def seed(job_module):
    return job_module("seed_reference_data")


def _by_path(files):
    return {f.path: f for f in files}


def test_files_are_deterministic_and_batched(seed):
    first, again = seed.seed_files(2), seed.seed_files(2)
    assert [(f.path, f.content) for f in first] == [(f.path, f.content) for f in again]
    batch_one = {f.path for f in seed.seed_files(1)}
    assert batch_one < {f.path for f in first}
    assert all(f.batch == 1 for f in seed.seed_files(1))
    with pytest.raises(ValueError, match="batches"):
        seed.seed_files(3)


def test_every_scenario_folder_gets_files(seed):
    folders = {f.path.rsplit("/", 1)[0] for f in seed.seed_files(2)}
    assert {
        "s01/order_lines_csv",
        "s01/price_list_json",
        "s01/shipments_parquet",
        "s01/promotions_xml",
        "s05/customer_changes",
        "s05/outlet_changes",
        "s08/crm/outlets",
        "s08/erp/products",
    } <= folders
    assert any(folder.startswith("s05/product_snapshots/snapshot_date=") for folder in folders)


def test_order_lines_keep_source_style_names_and_include_bad_rows(seed):
    """Bronze keeps what the source sends; silver renames, types and checks it (s06)."""
    content = _by_path(seed.seed_files(1))["s01/order_lines_csv/order_lines_20260105.csv"].content
    rows = list(csv.DictReader(io.StringIO(content.decode("utf-8")), delimiter=";"))
    assert list(rows[0]) == seed.ORDER_LINE_HEADER
    assert any(r["OutletID"] == "" for r in rows)  # has_outlet -> dropped and quarantined
    assert any(r["QuantityCases"] == "0" for r in rows)  # positive_quantity -> dropped and quarantined
    assert any(r["Currency"] == "CHF" for r in rows)  # known_currency -> warning only
    assert any(not r["QuantityCases"].lstrip("-").isdigit() and r["QuantityCases"] for r in rows)  # -> _rescued_data
    assert any(r["OutletID"] == "O005" for r in rows)  # outlet that only arrives in batch 2 (late dimension)


def test_batch_two_corrects_and_evolves_order_lines(seed):
    files = _by_path(seed.seed_files(2))
    day1 = list(
        csv.DictReader(
            io.StringIO(files["s01/order_lines_csv/order_lines_20260105.csv"].content.decode()), delimiter=";"
        )
    )
    day2 = list(
        csv.DictReader(
            io.StringIO(files["s01/order_lines_csv/order_lines_20260106.csv"].content.decode()), delimiter=";"
        )
    )
    assert "PromotionCode" in day2[0] and "PromotionCode" not in day1[0]  # new column -> addNewColumns
    keys_day1 = {(r["OrderID"], r["LineNumber"]) for r in day1}
    assert any((r["OrderID"], r["LineNumber"]) in keys_day1 for r in day2)  # a correction of a day-1 line


def test_cdc_feeds_have_deletes_ties_and_out_of_order_changes(seed):
    changes = [
        json.loads(line)
        for f in seed.seed_files(2)
        if f.path.startswith("s05/customer_changes/")
        for line in f.content.decode().splitlines()
    ]
    assert {c["op"] for c in changes} == {"I", "U", "D"}
    by_key = {}
    for c in changes:
        by_key.setdefault(c["customer_id"], []).append(c)
    assert any(
        len({c["changed_at"] for c in v}) < len(v) for v in by_key.values()
    )  # same timestamp, change_seq breaks the tie
    order_in_files = [c["changed_at"] for c in changes if c["customer_id"] == "C001"]
    assert order_in_files != sorted(order_in_files)  # an older change arrives after a newer one


def test_parquet_xml_and_json_files_parse(seed):
    files = _by_path(seed.seed_files(2))
    snapshot = next(f for p, f in files.items() if p.startswith("s05/product_snapshots/snapshot_date=2026-01-05/"))
    table = pq.read_table(io.BytesIO(snapshot.content))
    assert {"sku", "pack_volume_l", "abv_percent"} <= set(table.column_names)
    promotions = ET.fromstring(files["s01/promotions_xml/promotions_20260105.xml"].content)
    assert len(promotions.findall("promotion")) >= 2
    products = json.loads(files["s08/erp/products/products_20260105.json"].content)  # multiLine: one array
    assert isinstance(products, list) and {"sku", "changed_at"} <= set(products[0])


def test_write_never_rewrites_existing_files(seed, tmp_path):
    files = seed.seed_files(1)
    written = seed.write_files(tmp_path.as_posix(), files)
    assert len(written) == len(files)
    (tmp_path / files[0].path).write_bytes(b"changed by hand")
    assert seed.write_files(tmp_path.as_posix(), seed.seed_files(2)) == [
        f.path for f in seed.seed_files(2) if f.batch == 2
    ]
    assert (tmp_path / files[0].path).read_bytes() == b"changed by hand"
