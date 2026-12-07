#!/usr/bin/env python3
"""Write or check docs/reference/configuration.md: every setting of the template, from its source.

The page is generated, never edited: each section reads the files that define the settings, so it
cannot drift from them, and `--check` (ci/scripts/lint.sh) fails when the committed page is stale.

Sections, each left out when its files are not there (one CI option may have been deleted):
- values to fill in: the `<<FILL_ME>>` placeholders per file (design §11), outside docs, tests and
  READMEs (those explain the marker);
- Terraform layer variables (`infra/layers/*/variables.tf`): type, default and description as
  written; long types and defaults shortened to their shape (the file has the full text);
- bundle variables: the shared ones (`bundles/_shared/variables.yml`), their target values
  (`bundles/_shared/targets.yml`) and each bundle's own values (`databricks.yml`);
- the data product template's prompts (`templates/data-product/databricks_template_schema.json`);
- the configuration file schemas (`src/config/schemas/*.schema.json`), field by field;
- tool versions (`ci/versions.env`) and the CI settings (GitHub `vars.*`, Azure DevOps
  `.azuredevops/templates/variables.yml`).

Usage (from the repository root):
    config_reference.py --write    # regenerate the page
    config_reference.py --check    # exit 1 and print a diff when the page is stale
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import subprocess
import sys
import textwrap
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
PAGE = Path("docs/reference/configuration.md")
PLACEHOLDER = "<<FILL_ME>>"
# Longer types and defaults are shown by their shape (`map(object({…}))`); the file has the text.
SHORT = 60

# Workflows cannot describe their variables: described here, and the unit tests check that this
# lists exactly the `vars.*` the workflows use (ci/README.md "GitHub Actions" has the settings).
GITHUB_VARIABLES = {
    "AZURE_CLIENT_ID": (
        "Environment variable of each environment: its deploy SP (`dev`, `test`, `prod`) or Terraform SP"
        " (`infra-*`), from layer 00's `service_principal_application_ids`."
    ),
    "AZURE_TENANT_ID": "Repository variable: the Entra ID tenant of the service principals.",
    "DEV_RUNNER_LABELS": (
        "Repository variable: labels of the dev self-hosted runner group as a JSON list"
        " (pull request plans, the dev apply, the shared-dev run)."
    ),
    "RELEASE_RUNNER_LABELS": (
        "Repository variable: labels of the release self-hosted runner group as a JSON list"
        " (test, prod and account-global, from `main` only)."
    ),
    "DOCS_PUBLISH": "Repository variable, optional: `true` publishes the documentation site to GitHub Pages from `main`.",
}


# --- Markdown ------------------------------------------------------------------------------------

_CODE_SPAN = re.compile(r"(`+)(.+?)(?<!`)\1(?!`)")
_MARKDOWN_SPECIALS = str.maketrans(
    # `_` too: between non-word characters (`&gt;_&lt;`) a pair of underscores is emphasis.
    {"\\": "\\\\", "*": "\\*", "_": "\\_", "|": "\\|", "[": "\\[", "]": "\\]", "<": "&lt;", ">": "&gt;"}
)


def cell(text: str) -> str:
    """Text for a table cell: one line, Markdown and HTML escaped outside code, placeholders as code."""
    text = " ".join(text.split())
    out, last = [], 0
    for match in _CODE_SPAN.finditer(text):
        out.append(_plain(text[last : match.start()]))
        out.append(match.group(0))
        last = match.end()
    out.append(_plain(text[last:]))
    return "".join(out)


def _plain(text: str) -> str:
    parts = text.split(PLACEHOLDER)
    return f"`{PLACEHOLDER}`".join(part.translate(_MARKDOWN_SPECIALS) for part in parts)


def code(text: str) -> str:
    """Inline code for any text (a fence longer than the backticks inside it); empty text as `""`."""
    if not text:
        return '`""`'
    ticks = "`" * (max((len(run) for run in re.findall(r"`+", text)), default=0) + 1)
    return f"{ticks} {text} {ticks}" if text.startswith("`") or text.endswith("`") else f"{ticks}{text}{ticks}"


def table(headers: Sequence[str], rows: Sequence[Sequence[str]]) -> list[str]:
    lines = [f"| {' | '.join(headers)} |", f"|{'|'.join('---' for _ in headers)}|"]
    lines += [f"| {' | '.join(row)} |" for row in rows]
    return lines


def link(repo_path: str) -> str:
    """A repository link from the page (docs/reference/), as the other pages link to files."""
    return f"[`{repo_path}`](../../{repo_path})"


def shorten(text: str) -> str:
    """One-line text, or its shape when longer than SHORT: `map(object({…}))`, `{…}`, `[…]`."""
    text = " ".join(text.split())
    if len(text) <= SHORT:
        return text
    match = re.match(r"((?:\w+\()*)([{\[])", text)
    if match:
        calls, opener = match.groups()
        return f"{calls}{opener}…{'}' if opener == '{' else ']'}{')' * calls.count('(')}"
    return text[: SHORT - 1] + "…"


# --- Terraform variables -------------------------------------------------------------------------


@dataclass(frozen=True)
class TfVariable:
    name: str
    type: str
    default: str | None  # as written; None when the variable has no default (required)
    description: str
    sensitive: bool

    @property
    def required(self) -> bool:
        return self.default is None


@dataclass(frozen=True)
class _Token:
    kind: str  # comment, heredoc, string, open, close, newline, equals, word
    text: str


# A tokenizer, not an HCL parser (python-hcl2): the page shows types and defaults as written in the
# file, and a parser returns values to serialize again. It reads only what variables.tf files hold:
# blocks, attributes, strings with interpolations, heredocs and comments.
_HCL_TOKEN = re.compile(
    r"(?P<comment>#[^\n]*|//[^\n]*|/\*.*?\*/)"
    r"|(?P<heredoc><<-?(?P<marker>\w+)\n.*?\n[ \t]*(?P=marker)(?=\n|$))"
    r'|(?P<string>"(?:[^"\\$]|\\.|\$(?!\{)|\$\{(?:[^{}]|\{[^{}]*\})*\})*")'
    r"|(?P<open>[{\[(])|(?P<close>[}\])])"
    r"|(?P<newline>\n)|(?P<space>[ \t\r]+)"
    r"|(?P<equals>(?<![=!<>])=(?![=>]))"
    r"|(?P<word>[^\s\"#{}\[\]()=]+|=+>?|[=!<>]=)",
    re.DOTALL,
)


def _hcl_tokens(text: str) -> list[_Token]:
    tokens, position = [], 0
    while position < len(text):
        match = _HCL_TOKEN.match(text, position)
        if match is None:
            raise ValueError(f"cannot read HCL at offset {position}: {text[position : position + 40]!r}")
        kind = match.lastgroup if match.lastgroup != "marker" else "heredoc"
        kind = "heredoc" if match.group("heredoc") else kind
        if kind != "space":
            tokens.append(_Token(kind, match.group(0)))
        else:
            tokens.append(_Token("space", " "))
        position = match.end()
    return tokens


def _expression(tokens: list[_Token], start: int) -> tuple[str, int]:
    """The expression starting at `start` (to the end of its line at depth 0), without comments.

    Heredocs keep their lines (`_string_value` reads them); callers collapse types and defaults.
    """
    depth, parts, index = 0, [], start
    while index < len(tokens):
        token = tokens[index]
        if token.kind == "open":
            depth += 1
        elif token.kind == "close":
            if depth == 0:
                break
            depth -= 1
        elif token.kind == "newline" and depth == 0:
            break
        if token.kind not in {"comment", "newline"}:
            parts.append(token.text)
        elif token.kind == "newline":
            parts.append(" ")
        index += 1
    return "".join(parts).strip(), index


def _string_value(expression: str) -> str:
    """The text of a quoted string or heredoc expression, on one line."""
    if expression.startswith("<<"):
        lines = expression.split("\n")[1:-1]
        body = textwrap.dedent("\n".join(lines)) if expression.startswith("<<-") else "\n".join(lines)
        return " ".join(body.split())
    if expression.startswith('"') and expression.endswith('"'):
        return re.sub(r"\\(.)", lambda m: {"n": " ", "t": " "}.get(m.group(1), m.group(1)), expression[1:-1])
    return expression


def terraform_variables(text: str) -> list[TfVariable]:
    """The `variable` blocks of a Terraform file, in file order."""
    tokens = _hcl_tokens(text)
    significant = [i for i, t in enumerate(tokens) if t.kind not in {"space", "comment", "newline"}]
    variables, depth, cursor = [], 0, 0
    while cursor < len(significant):
        index = significant[cursor]
        token = tokens[index]
        if token.kind == "open":
            depth += 1
        elif token.kind == "close":
            depth -= 1
        elif depth == 0 and token.kind == "word" and token.text == "variable":
            name_index, brace_index = significant[cursor + 1], significant[cursor + 2]
            if tokens[name_index].kind != "string" or tokens[brace_index].text != "{":
                raise ValueError(f"unexpected variable block near {tokens[name_index].text!r}")
            attributes, end = _block_attributes(tokens, brace_index + 1)
            variables.append(_variable(_string_value(tokens[name_index].text), attributes))
            cursor = next((i for i, position in enumerate(significant) if position >= end), len(significant))
            continue
        cursor += 1
    return variables


def _block_attributes(tokens: list[_Token], start: int) -> tuple[dict[str, str], int]:
    """The `name = expression` attributes of a block body (nested blocks skipped); index after `}`."""
    attributes: dict[str, str] = {}
    index, line_start = start, True
    while index < len(tokens):
        token = tokens[index]
        if token.kind in {"space", "comment"}:
            index += 1
            continue
        if token.kind == "newline":
            line_start = True
            index += 1
            continue
        if token.kind == "close":
            return attributes, index + 1
        following = _next_significant(tokens, index + 1)
        if line_start and token.kind == "word" and following is not None and tokens[following].kind == "equals":
            value_start = _next_significant(tokens, following + 1)
            if value_start is None:
                raise ValueError(f"attribute {token.text} has no value")
            attributes[token.text], index = _expression(tokens, value_start)
        elif line_start and token.kind == "word" and following is not None and tokens[following].text == "{":
            index = _skip_block(tokens, following + 1)  # validation { ... }
        else:
            index += 1
        line_start = False
    raise ValueError("unterminated block")


def _next_significant(tokens: list[_Token], start: int) -> int | None:
    for index in range(start, len(tokens)):
        if tokens[index].kind not in {"space", "comment"}:
            return index
    return None


def _skip_block(tokens: list[_Token], start: int) -> int:
    depth, index = 1, start
    while depth:
        depth += {"open": 1, "close": -1}.get(tokens[index].kind, 0)
        index += 1
    return index


def _variable(name: str, attributes: dict[str, str]) -> TfVariable:
    return TfVariable(
        name=name,
        type=" ".join(attributes.get("type", "any").split()),
        default=" ".join(attributes["default"].split()) if "default" in attributes else None,
        description=_string_value(attributes.get("description", "")),
        sensitive=attributes.get("sensitive") == "true",
    )


# --- JSON schemas --------------------------------------------------------------------------------


@dataclass(frozen=True)
class Field:
    path: str
    type: str
    required: bool
    description: str


def _resolve(schema: dict, node: dict) -> dict:
    """A node with its local `$ref` (`#/$defs/<name>`) merged in; the node's own keys win."""
    reference = node.get("$ref")
    if not reference:
        return node
    if not reference.startswith("#/"):
        raise ValueError(f"only local references are supported: {reference}")
    target: dict = schema
    for part in reference[2:].split("/"):
        target = target[part]
    return {**_resolve(schema, target), **{k: v for k, v in node.items() if k != "$ref"}}


def _type(schema: dict, node: dict) -> str:
    node = _resolve(schema, node)
    if "const" in node:
        return f"`{json.dumps(node['const'])}`"
    if "enum" in node:
        return "one of " + ", ".join(f"`{value}`" for value in node["enum"])
    kind = node.get("type", "any")
    kinds = " or ".join(kind) if isinstance(kind, list) else kind
    if kind == "array" and isinstance(node.get("items"), dict):
        return f"array of {_type(schema, node['items'])}"
    if kind == "object" and isinstance(node.get("additionalProperties"), dict) and "properties" not in node:
        return f"map of {_type(schema, node['additionalProperties'])}"
    return kinds


def schema_fields(schema: dict, node: dict | None = None, prefix: str = "") -> list[Field]:
    """Every field of a schema, depth first: `tables`, `tables[].name` (arrays of objects as `[]`)."""
    node = _resolve(schema, schema if node is None else node)
    fields: list[Field] = []
    required = set(node.get("required", []))
    for name, child in (node.get("properties") or {}).items():
        resolved = _resolve(schema, child)
        path = f"{prefix}{name}"
        fields.append(Field(path, _type(schema, child), name in required, resolved.get("description", "")))
        if resolved.get("type") == "object" and "properties" in resolved:
            fields += schema_fields(schema, resolved, f"{path}.")
        items = resolved.get("items")
        if resolved.get("type") == "array" and isinstance(items, dict) and "properties" in _resolve(schema, items):
            fields += schema_fields(schema, items, f"{path}[].")
    return fields


def schema_rules(schema: dict, node: dict | None = None, prefix: str = "") -> list[tuple[str, str]]:
    """The conditional rules (`allOf` of if/then) of a schema, with the place they apply to."""
    node = _resolve(schema, schema if node is None else node)
    rules = [(prefix.rstrip(".") or "(top level)", json.dumps(rule)) for rule in node.get("allOf", [])]
    for name, child in (node.get("properties") or {}).items():
        resolved = _resolve(schema, child)
        if resolved.get("type") == "object" and "properties" in resolved:
            rules += schema_rules(schema, resolved, f"{prefix}{name}.")
        items = resolved.get("items")
        if resolved.get("type") == "array" and isinstance(items, dict):
            rules += schema_rules(schema, items, f"{prefix}{name}[].")
    return rules


# --- key/value settings --------------------------------------------------------------------------


def key_values(text: str, *, separator: str) -> list[tuple[str, str, str]]:
    """`KEY<separator>value` lines (indented or not) with the comment lines right above each."""
    settings, comment = [], []
    pattern = re.compile(rf"^\s*([A-Z][A-Z0-9_]*)\s*{re.escape(separator)}\s*(.*?)\s*$")
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            comment.append(stripped.lstrip("#").strip())
            continue
        match = pattern.match(line)
        if match:
            settings.append((match.group(1), match.group(2), " ".join(comment)))
        comment = []
    return settings


def github_variables(repo: Path) -> dict[str, list[str]]:
    """`vars.<NAME>` of the GitHub workflows -> the workflow files that use it."""
    used: dict[str, set[str]] = {}
    for workflow in sorted((repo / ".github" / "workflows").glob("*.yml")):
        for name in re.findall(r"\bvars\.([A-Z][A-Z0-9_]*)", workflow.read_text(encoding="utf-8")):
            used.setdefault(name, set()).add(workflow.name)
    return {name: sorted(files) for name, files in sorted(used.items())}


# --- placeholders --------------------------------------------------------------------------------


def _repository_files(repo: Path) -> list[str]:
    """Tracked and new (not ignored) files; every file when `repo` is not a git work tree."""
    try:
        result = subprocess.run(
            ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
            cwd=repo,
            capture_output=True,
            check=True,
        )
        names = [name for name in result.stdout.decode("utf-8").split("\0") if name]
        if (repo / ".git").exists():
            return sorted(name for name in names if (repo / name).is_file())
    except (OSError, subprocess.CalledProcessError):
        pass
    return sorted(p.relative_to(repo).as_posix() for p in repo.rglob("*") if p.is_file() and ".git" not in p.parts)


def fill_me(repo: Path) -> dict[str, int]:
    """`<<FILL_ME>>` count per file where a value goes; docs, tests and READMEs only explain it."""
    counts = {}
    for name in _repository_files(repo):
        if name.startswith(("docs/", "tests/")) or name in {"PROGRESS.md", "ci/scripts/config_reference.py"}:
            continue
        # These files explain the marker to a reader; they do not hold values to fill in.
        if name.rsplit("/", 1)[-1] in {"README.md", "CONTRIBUTING.md", "pull_request_template.md"}:
            continue
        try:
            text = (repo / name).read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        if PLACEHOLDER in text:
            counts[name] = text.count(PLACEHOLDER)
    return counts


# --- sections ------------------------------------------------------------------------------------


def _section_fill_me(repo: Path) -> list[str]:
    counts = fill_me(repo)
    if not counts:
        return []
    rows = [[link(name), str(count)] for name, count in counts.items()]
    return [
        "## Values to fill in",
        "",
        f"Company values are marked {code(PLACEHOLDER)} (names, IDs, groups, addresses): replace each one",
        "before the first deployment. The design's list of decisions behind them is in the design",
        "specification (§11); files under `templates/` are filled in per data product when it is created.",
        "",
        *table(["File", "Placeholders"], rows),
        "",
    ]


def _value_files(repo: Path, layer: Path) -> list[str]:
    """The variable files a layer is applied with, as lib.sh's tf_var_files passes them: in an
    environment folder common.tfvars and <layer>.tfvars, in _global only <layer>.tfvars; plus the
    bootstrap example of layer 00 (applied by hand, infra/README.md)."""
    stem = layer.name.split("-", 1)[1]
    files = []
    for env in sorted(p for p in (repo / "infra" / "envs").glob("*") if p.is_dir()):
        own = env / f"{layer.name}.tfvars"
        if own.is_file():
            common = env / "common.tfvars"
            files += [common, own] if env.name != "_global" and common.is_file() else [own]
        files += sorted(p for p in env.glob(f"{stem}.tfvars*") if p.is_file())
    return [p.relative_to(repo).as_posix() for p in files]


def _section_terraform(repo: Path) -> list[str]:
    layers = sorted(p.parent for p in (repo / "infra" / "layers").glob("*/variables.tf"))
    if not layers:
        return []
    lines = [
        "## Terraform layer variables",
        "",
        "One root module per layer, applied per environment with that environment's variable files",
        "(infra/README.md). A variable without a default is required. Types and defaults longer than a",
        "line are shown by their shape; the layer's `variables.tf` has them in full, with their",
        "validation rules.",
        "",
    ]
    for layer in layers:
        relative = layer.relative_to(repo).as_posix()
        variables = terraform_variables((layer / "variables.tf").read_text(encoding="utf-8"))
        rows = []
        for variable in variables:
            default = "required" if variable.required else code(shorten(variable.default or ""))
            description = ("Sensitive. " if variable.sensitive else "") + variable.description
            rows.append([code(variable.name), code(shorten(variable.type)), default, cell(description)])
        values = _value_files(repo, layer)
        lines += [f"### {layer.name}", "", f"Declared in {link(relative + '/variables.tf')}."]
        if values:
            lines.append("Values: " + ", ".join(link(v) for v in values) + ".")
        lines += ["", *table(["Variable", "Type", "Default", "Description"], rows), ""]
    return lines


def _yaml_value(value: object) -> str:
    if isinstance(value, str):
        return value
    # A plain scalar dumps as "1000\n...\n": "..." is YAML's document end marker, not the value.
    return yaml.safe_dump(value, default_flow_style=True, width=10_000).removesuffix("...\n").strip()


def _bundle_value(spec: object) -> str:
    if not isinstance(spec, dict):
        return code(shorten(_yaml_value(spec)))
    if "lookup" in spec:
        (kind, name), *_ = spec["lookup"].items()
        return f"lookup: {kind} {code(str(name))}"
    if "default" in spec:
        return code(shorten(_yaml_value(spec["default"])))
    return "required"


def _bundle_files(repo: Path) -> list[Path]:
    found = [*repo.glob("bundles/**/databricks.yml"), *repo.glob("migration/**/databricks.yml")]
    return sorted(p for p in found if ".databricks" not in p.parts)


def _section_bundles(repo: Path) -> list[str]:
    shared_file = repo / "bundles" / "_shared" / "variables.yml"
    if not shared_file.is_file():
        return []
    shared = yaml.safe_load(shared_file.read_text(encoding="utf-8")).get("variables") or {}
    rows = [
        [code(name), _bundle_value(spec), cell(str((spec or {}).get("description", "")))]
        for name, spec in shared.items()
    ]
    lines = [
        "## Bundle variables",
        "",
        "Every bundle includes the shared variables. One declared there without a default is required:",
        "each bundle sets it in its `databricks.yml`. A shared default cannot be replaced by a bundle's",
        "own default (the included one wins); it changes per target, on the resource, or with `--var`",
        "(the header of the file explains why).",
        "",
        f"### Shared: {link('bundles/_shared/variables.yml')}",
        "",
        *table(["Variable", "Default", "Description"], rows),
        "",
    ]
    targets_file = repo / "bundles" / "_shared" / "targets.yml"
    if targets_file.is_file():
        targets = yaml.safe_load(targets_file.read_text(encoding="utf-8")).get("targets") or {}
        names = list(targets)
        per_variable: dict[str, dict[str, str]] = {}
        for target, settings in targets.items():
            for name, value in ((settings or {}).get("variables") or {}).items():
                per_variable.setdefault(name, {})[target] = _bundle_value(value)
        if per_variable:
            target_rows = [[code(name), *(values.get(t, "") for t in names)] for name, values in per_variable.items()]
            lines += [
                f"Values per target ({link('bundles/_shared/targets.yml')}):",
                "",
                *table(["Variable", *names], target_rows),
                "",
            ]
    for bundle in _bundle_files(repo):
        document = yaml.safe_load(bundle.read_text(encoding="utf-8")) or {}
        own = document.get("variables") or {}
        if not own:
            continue
        bundle_rows = []
        for name, spec in own.items():
            note = "shared" if name in shared else cell(str((spec or {}).get("description", "")))
            bundle_rows.append([code(name), _bundle_value(spec), note])
        lines += [f"### {link(bundle.relative_to(repo).as_posix())}", ""]
        lines += [*table(["Variable", "Value", "Description"], bundle_rows), ""]
        overrides = {
            target: sorted((settings or {}).get("variables") or {})
            for target, settings in (document.get("targets") or {}).items()
            if (settings or {}).get("variables")
        }
        for target, names in overrides.items():
            lines += [f"Target `{target}` sets: " + ", ".join(code(n) for n in names) + ".", ""]
    return lines


def _section_template(repo: Path) -> list[str]:
    path = repo / "templates" / "data-product" / "databricks_template_schema.json"
    if not path.is_file():
        return []
    properties = json.loads(path.read_text(encoding="utf-8")).get("properties") or {}
    rows = []
    for name, spec in sorted(properties.items(), key=lambda item: item[1].get("order", 0)):
        allowed = ", ".join(code(str(v)) for v in spec.get("enum", []))
        default = code(str(spec["default"])) if "default" in spec else "required"
        rows.append([code(name), default, allowed, cell(spec.get("description", ""))])
    return [
        "## Data product template",
        "",
        f"The prompts of `just new-product` / `databricks bundle init templates/data-product`, in order ({link(path.relative_to(repo).as_posix())}).",
        "",
        *table(["Prompt", "Default", "Allowed values", "Description"], rows),
        "",
    ]


def _section_schemas(repo: Path) -> list[str]:
    paths = sorted((repo / "src" / "config" / "schemas").glob("*.schema.json"))
    if not paths:
        return []
    lines = [
        "## Configuration files",
        "",
        "The YAML configuration files are validated against these JSON schemas in CI",
        "(tests/contract); editors with a YAML language server validate them while typing.",
        "",
    ]
    for path in paths:
        schema = json.loads(path.read_text(encoding="utf-8"))
        rows = [
            [code(f.path), cell(f.type), "yes" if f.required else "", cell(f.description)]
            for f in schema_fields(schema)
        ]
        lines += [
            f"### {schema.get('title', path.stem)}",
            "",
            f"{link(path.relative_to(repo).as_posix())}: {cell(schema.get('description', ''))}",
            "",
        ]
        lines += [*table(["Field", "Type", "Required", "Description"], rows), ""]
        rules = schema_rules(schema)
        if rules:
            lines += ["Conditional rules:", ""]
            lines += [f"- {code(place)}: {code(rule)}" for place, rule in rules]
            lines.append("")
    return lines


def _section_versions(repo: Path) -> list[str]:
    path = repo / "ci" / "versions.env"
    if not path.is_file():
        return []
    rows = [
        [code(key), code(value), cell(note)]
        for key, value, note in key_values(path.read_text(encoding="utf-8"), separator="=")
    ]
    return [
        "## Tool versions",
        "",
        f"{link('ci/versions.env')}: the one place for tool versions of CI, the devcontainer and the hooks.",
        "",
        *table(["Key", "Version", "Note"], rows),
        "",
    ]


def _section_ci(repo: Path) -> list[str]:
    lines: list[str] = []
    used = github_variables(repo)
    if used:
        unknown = sorted(set(used) - set(GITHUB_VARIABLES))
        if unknown:
            raise ValueError(f"describe the GitHub variables {unknown} in GITHUB_VARIABLES ({__file__})")
        rows = [
            [code(name), ", ".join(link(f".github/workflows/{f}") for f in files), cell(GITHUB_VARIABLES[name])]
            for name, files in used.items()
        ]
        lines += [
            "## GitHub Actions variables",
            "",
            'Set in the repository or environment settings (ci/README.md "GitHub Actions"); never secrets.',
            "",
            *table(["Variable", "Used in", "Description"], rows),
            "",
        ]
    path = repo / ".azuredevops" / "templates" / "variables.yml"
    if path.is_file():
        rows = [
            [code(k), code(v), cell(note)] for k, v, note in key_values(path.read_text(encoding="utf-8"), separator=":")
        ]
        lines += [
            "## Azure DevOps variables",
            "",
            f"{link('.azuredevops/templates/variables.yml')}, read by every pipeline when a run is queued.",
            "",
            *table(["Variable", "Value", "Description"], rows),
            "",
        ]
    return lines


def render(repo: Path) -> str:
    lines = [
        "# Configuration reference",
        "",
        "<!-- Generated by ci/scripts/config_reference.py from the files each section names: do not edit.",
        "     Regenerate with: uv run --frozen python ci/scripts/config_reference.py --write -->",
        "",
        "Every setting of the template, read from the file that defines it; ci/scripts/lint.sh fails when",
        "this page and those files disagree.",
        "",
    ]
    for section in (
        _section_fill_me,
        _section_terraform,
        _section_bundles,
        _section_template,
        _section_schemas,
        _section_versions,
        _section_ci,
    ):
        lines += section(repo)
    return "\n".join(lines).rstrip("\n") + "\n"


def _diff(expected: str, actual: str) -> Iterator[str]:
    return difflib.unified_diff(
        actual.splitlines(keepends=True), expected.splitlines(keepends=True), str(PAGE), f"{PAGE} (expected)"
    )


def main(argv: Sequence[str] | None = None, repo: Path = REPO_ROOT) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true", help="regenerate the page")
    mode.add_argument("--check", action="store_true", help="fail with a diff when the page is stale")
    args = parser.parse_args(argv)
    expected = render(repo)
    page = repo / PAGE
    if args.write:
        page.parent.mkdir(parents=True, exist_ok=True)
        page.write_bytes(expected.encode("utf-8"))
        return 0
    actual = page.read_text(encoding="utf-8") if page.is_file() else ""
    if actual == expected:
        return 0
    sys.stdout.writelines(_diff(expected, actual))
    print(
        f"\n{PAGE} is stale: run `uv run --frozen python ci/scripts/config_reference.py --write`",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
