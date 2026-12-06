"""Static checks of every AI/BI dashboard definition (*.lvdash.json) in bundles/ and templates/.

`bundle validate` only checks that the file exists; a dashboard with a wrong widget version or a
field that is not bound to its query deploys fine and then shows "unsupported widget definition".
These checks catch the common mistakes without a workspace.
"""

from __future__ import annotations

import json
import re

import pytest

from bundle_support import REPO_ROOT

DASHBOARDS = sorted(
    p.relative_to(REPO_ROOT)
    for folder in ("bundles", "templates")
    for p in (REPO_ROOT / folder).rglob("*.lvdash.json*")  # templates use .lvdash.json.tmpl
)

# Spec version per widget type (a wrong version breaks the widget silently).
WIDGET_VERSIONS = {
    "counter": 2,
    "table": 2,
    "line": 3,
    "bar": 3,
    "pie": 3,
    "area": 3,
    "scatter": 3,
    "filter-single-select": 2,
    "filter-multi-select": 2,
    "filter-date-range-picker": 2,
}
QUALIFIED_FROM = re.compile(r"\b(FROM|JOIN)\s+`?\w+`?\.`?\w+", re.IGNORECASE)


def load(path) -> dict:
    text = (REPO_ROOT / path).read_text(encoding="utf-8")
    # Template placeholders ({{.product_name}}) are plain text inside JSON strings.
    return json.loads(text)


def test_repository_has_dashboards():
    assert DASHBOARDS, "expected at least one *.lvdash.json"


@pytest.mark.parametrize("path", DASHBOARDS, ids=lambda p: p.as_posix())
def test_datasets_are_portable(path):
    dashboard = load(path)
    for dataset in dashboard["datasets"]:
        lines = dataset["queryLines"]
        # queryLines are concatenated verbatim: a missing trailing space glues two lines together.
        for line in lines[:-1]:
            assert line.endswith((" ", "\n")), f"{dataset['name']}: line must end with a space: {line!r}"
        query = "".join(lines)
        # Bare table names only: dataset_catalog / dataset_schema select the environment.
        assert not QUALIFIED_FROM.search(query), f"{dataset['name']}: use bare table names, not catalog.schema.table"


@pytest.mark.parametrize("path", DASHBOARDS, ids=lambda p: p.as_posix())
def test_widgets_are_bound_to_their_queries(path):
    dashboard = load(path)
    datasets = {d["name"] for d in dashboard["datasets"]}
    for page in dashboard["pages"]:
        assert page["pageType"] in ("PAGE_TYPE_CANVAS", "PAGE_TYPE_GLOBAL_FILTERS")
        for item in page["layout"]:
            widget = item["widget"]
            if "multilineTextboxSpec" in widget:
                continue
            spec = widget["spec"]
            kind = spec["widgetType"]
            expected = WIDGET_VERSIONS[kind]
            assert spec["version"] == expected, f"{widget['name']}: {kind} needs version {expected}"
            queries = {q["name"]: q["query"] for q in widget["queries"]}
            for query in queries.values():
                assert query["datasetName"] in datasets, f"{widget['name']}: unknown dataset {query['datasetName']}"
            fields = {f["name"] for q in queries.values() for f in q["fields"]}
            encodings = spec["encodings"]
            if kind == "table":
                bound = [c["fieldName"] for c in encodings["columns"]]
            elif kind.startswith("filter-"):
                bound = [f["fieldName"] for f in encodings["fields"]]
                assert all(f["queryName"] in queries for f in encodings["fields"]), widget["name"]
            else:
                bound = [e["fieldName"] for e in encodings.values() if "fieldName" in e]
                # Multi-series axes list their fields: "y": {"fields": [{"fieldName": ...}]}.
                bound += [f["fieldName"] for e in encodings.values() for f in e.get("fields", [])]
            missing = sorted(set(bound) - fields)
            assert not missing, f"{widget['name']}: encodings use fields not in the query: {missing}"
            if kind == "counter":
                assert "color" not in encodings["value"], f"{widget['name']}: counters take no color"
