"""A recording stand-in for `pyspark.pipelines`, used to check pipeline graphs without a workspace.

Pipeline files only declare datasets: importing them with this module in place of the real one
records every table, view, flow and expectation they declare, and every configuration key they
read through `spark.conf.get`. Contract tests compare that graph with the bundle's pipeline
configuration. Dataset functions are recorded, never called by the loader (their sources, such as Auto Loader or
Kafka, do not exist locally); their logic is tested through the pure functions they call.
"""

from __future__ import annotations

import os
import re
import runpy
import sys
import types
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from unittest import mock

import pyspark


@dataclass
class Dataset:
    kind: str  # table | materialized_view | temporary_view | streaming_table
    name: str
    options: dict
    expectations: list[tuple[str, str, str]] = field(default_factory=list)  # (action, name, constraint)
    source_file: str = ""
    function: Callable | None = None  # the decorated function (tests may call it with a mock spark)


@dataclass
class Flow:
    kind: str  # auto_cdc | auto_cdc_from_snapshot | append
    target: str
    options: dict
    source_file: str = ""


@dataclass
class Graph:
    datasets: dict[str, Dataset] = field(default_factory=dict)
    flows: list[Flow] = field(default_factory=list)
    sinks: dict[str, dict] = field(default_factory=dict)
    conf_keys: set[str] = field(default_factory=set)
    current_file: str = ""

    def add(self, dataset: Dataset) -> None:
        if dataset.name in self.datasets:
            raise ValueError(f"dataset {dataset.name} declared twice")
        dataset.source_file = self.current_file
        self.datasets[dataset.name] = dataset

    def targets(self) -> set[str]:
        """Names written by flows (AUTO CDC or append) — they must be declared datasets too."""
        return {flow.target for flow in self.flows}


_EXPECT_ACTIONS = {"expect": "warn", "expect_or_drop": "drop", "expect_or_fail": "fail"}


def _module(graph: Graph) -> types.ModuleType:
    dp = types.ModuleType("pyspark.pipelines")

    def dataset_decorator(kind: str):
        def decorator(function: Callable | None = None, *, name: str | None = None, **options):
            def register(fn: Callable) -> Callable:
                expectations = list(getattr(fn, "_expectations", []))
                graph.add(Dataset(kind, name or fn.__name__, options, expectations, function=fn))
                return fn

            return register(function) if callable(function) else register

        return decorator

    dp.table = dataset_decorator("table")
    dp.materialized_view = dataset_decorator("materialized_view")
    dp.temporary_view = dataset_decorator("temporary_view")

    def expectation(action: str, many: bool):
        def decorator(*args):
            pairs = list(args[0].items()) if many else [(args[0], args[1])]

            def attach(fn: Callable) -> Callable:
                fn._expectations = [*getattr(fn, "_expectations", []), *[(action, n, c) for n, c in pairs]]
                return fn

            return attach

        return decorator

    for function_name, action in _EXPECT_ACTIONS.items():
        setattr(dp, function_name, expectation(action, many=False))
        setattr(dp, function_name.replace("expect", "expect_all"), expectation(action, many=True))

    def create_streaming_table(name: str, **options):
        expectations = []
        for key, action in (("expect_all", "warn"), ("expect_all_or_drop", "drop"), ("expect_all_or_fail", "fail")):
            expectations += [(action, n, c) for n, c in (options.pop(key, None) or {}).items()]
        graph.add(Dataset("streaming_table", name, options, expectations))

    def create_auto_cdc_flow(**options):
        graph.flows.append(Flow("auto_cdc", options["target"], options, graph.current_file))

    def create_auto_cdc_from_snapshot_flow(**options):
        graph.flows.append(Flow("auto_cdc_from_snapshot", options["target"], options, graph.current_file))

    def append_flow(*, target: str, **options):
        def register(fn: Callable) -> Callable:
            flow_options = {"name": options.get("name", fn.__name__), **options}
            graph.flows.append(Flow("append", target, flow_options, graph.current_file))
            return fn

        return register

    def create_sink(name: str, **options):
        graph.sinks[name] = options

    dp.create_streaming_table = create_streaming_table
    dp.create_auto_cdc_flow = create_auto_cdc_flow
    dp.create_auto_cdc_from_snapshot_flow = create_auto_cdc_from_snapshot_flow
    dp.append_flow = append_flow
    dp.create_sink = create_sink
    return dp


def _fake_spark(graph: Graph, configuration: dict[str, str]) -> mock.MagicMock:
    spark = mock.MagicMock(name="spark")

    def get(key: str, *default):
        graph.conf_keys.add(key)
        if key in configuration:
            return configuration[key]
        if default:
            return default[0]
        raise KeyError(f"pipeline configuration has no key {key!r}")

    spark.conf.get.side_effect = get
    return spark


_SQL_DATASET = re.compile(
    r"CREATE\s+(?:OR\s+REFRESH\s+)?(?:PRIVATE\s+|TEMPORARY\s+)?"
    r"(STREAMING\s+TABLE|MATERIALIZED\s+VIEW|VIEW)\s+([\w.${}]+)",
    re.IGNORECASE,
)
_SQL_FLOW = re.compile(r"CREATE\s+FLOW\s+(\w+)\s+AS\s+AUTO\s+CDC\s+(?:ONCE\s+)?INTO\s+([\w.${}]+)", re.IGNORECASE)
_SQL_CONF = re.compile(r"\$\{([\w.]+)\}")
_SQL_EXPECT = re.compile(
    r"CONSTRAINT\s+(\w+)\s+EXPECT\s*\((.+?)\)\s*(?:ON\s+VIOLATION\s+(DROP\s+ROW|FAIL\s+UPDATE))?",
    re.IGNORECASE,
)
_SQL_KINDS = {"STREAMING TABLE": "streaming_table", "MATERIALIZED VIEW": "materialized_view", "VIEW": "temporary_view"}
_SQL_ACTIONS = {"DROP ROW": "drop", "FAIL UPDATE": "fail"}


def _load_sql(graph: Graph, path: Path, configuration: dict[str, str]) -> None:
    text = re.sub(r"--[^\n]*", "", path.read_text(encoding="utf-8"))
    for key in _SQL_CONF.findall(text):
        graph.conf_keys.add(key)
        if key not in configuration:
            raise KeyError(f"{path.name}: pipeline configuration has no key {key!r}")
    for statement in text.split(";"):
        dataset = _SQL_DATASET.search(statement)
        if dataset:
            kind = _SQL_KINDS[" ".join(dataset.group(1).upper().split())]
            expectations = [
                (_SQL_ACTIONS.get(" ".join((action or "").upper().split()), "warn"), name, constraint)
                for name, constraint, action in _SQL_EXPECT.findall(statement)
            ]
            graph.add(Dataset(kind, dataset.group(2), {}, expectations))
        flow = _SQL_FLOW.search(statement)
        if flow:
            graph.flows.append(Flow("auto_cdc", flow.group(2), {"name": flow.group(1)}, graph.current_file))


def load(pipeline_root: Path, configuration: dict[str, str], include: str = "transformations/**/*") -> Graph:
    """Declare every source file of a pipeline (like the bundle's `glob` library) and return the graph.

    `pipeline_root` is the pipeline's root_path: it is put on sys.path, as the pipeline runtime does,
    so `from utilities.x import y` works. Raises KeyError when a file reads a configuration key that
    the bundle does not set (and gives no default).

    Files often build Column expressions at import (`sequence_by=F.struct(...)`). In Spark Connect
    mode, which serverless runs, PySpark builds them as plain expressions without a session, so
    loading a graph never starts Spark.
    """
    graph = Graph()
    dp = _module(graph)
    spark = _fake_spark(graph, configuration)
    root = Path(pipeline_root)
    files = sorted(p for p in root.glob(include) if p.suffix in (".py", ".sql"))
    saved_attribute = getattr(pyspark, "pipelines", None)
    # Swap only the `pyspark.pipelines` entry. Patching all of sys.modules would, on exit, also drop
    # every module first imported while loading (pandas, pyspark.sql.connect), and C extensions such
    # as pandas cannot be imported a second time in the same process.
    saved_module = sys.modules.get("pyspark.pipelines")
    sys.modules["pyspark.pipelines"] = dp
    sys.path.insert(0, str(root))
    with mock.patch.dict(os.environ, {"SPARK_CONNECT_MODE_ENABLED": "1"}):
        pyspark.pipelines = dp
        try:
            for path in files:
                graph.current_file = path.relative_to(root).as_posix()
                if path.suffix == ".py":
                    runpy.run_path(str(path), init_globals={"spark": spark}, run_name="pipeline")
                else:
                    _load_sql(graph, path, configuration)
        finally:
            sys.path.remove(str(root))
            if saved_module is None:
                del sys.modules["pyspark.pipelines"]
            else:
                sys.modules["pyspark.pipelines"] = saved_module
            if saved_attribute is None:
                del pyspark.pipelines
            else:
                pyspark.pipelines = saved_attribute
            for name in [m for m in sys.modules if m == "utilities" or m.startswith("utilities.")]:
                del sys.modules[name]  # every scenario has its own `utilities` package
    return graph
