"""The documentation site (mkdocs.yml, docs/) builds strictly and has the structure the design asks for.

- `mkdocs build --strict` passes: every page is in the nav, every link and anchor resolves (the hook
  docs/hooks/repository.py fails the build on a repository link to nothing).
- The pages of design §9 exist, each kind with its structure: decision guides with a decision tree
  and a comparison table, how-tos with steps and a check, patterns with "use when / avoid when".
- Every README of the repository is a page of the site (one source of truth, rendered, not copied).
- The feature-status register lists every file that carries a status flag, with a date and a source.
- The quickstart in README.md and docs/index.md is the same text, and its commands exist.
"""

from __future__ import annotations

import posixpath
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCS = REPO_ROOT / "docs"
MKDOCS_YML = REPO_ROOT / "mkdocs.yml"

# The pages of design §2 and §9, by section (docs/<section>/<page>.md).
ARCHITECTURE = ["overview", "environments", "networking", "unity-catalog", "medallion", "cicd"]
DECISIONS = [
    "orchestration",
    "dataset-types",
    "ingestion",
    "change-data",
    "compute",
    "triggers",
    "table-layout",
    "terraform-vs-bundles",
    "metadata-driven",
    "catalog-strategy",
]
HOW_TO = [
    "add-source",
    "add-table",
    "add-environment",
    "add-domain",
    "onboard-users",
    "run-backfill",
    "migrate-adf-pipeline",
    "migrate-synapse-procedure",
    "adopt-existing-job",
]
GOVERNANCE = ["naming", "access-model", "tagging-classification", "lineage"]
OPERATIONS = ["observability", "cost-controls", "runbooks"]
STANDARDS = ["coding", "data-quality", "documentation", "pull-requests", "production-readiness"]
PATTERNS = [
    "s01-files",
    "s02-relational",
    "s03-saas-api",
    "s04-streaming",
    "s05-cdc-scd",
    "s06-silver",
    "s07-gold",
    "s08-metadata-driven",
    "s09-backfill",
    "s10-shared-library",
]
REQUIRED_PAGES = [
    "index.md",
    "troubleshooting.md",
    "faq.md",
    "reference/configuration.md",
    "reference/feature-status.md",
    "reference/glossary.md",
    "reference/security-exceptions.md",
    "migration/index.md",
    *(f"architecture/{page}.md" for page in ARCHITECTURE),
    *(
        f"{section}/index.md"
        for section in ("decisions", "how-to", "patterns", "governance", "operations", "standards")
    ),
    *(f"decisions/{page}.md" for page in DECISIONS),
    *(f"how-to/{page}.md" for page in HOW_TO),
    *(f"governance/{page}.md" for page in GOVERNANCE),
    *(f"operations/{page}.md" for page in OPERATIONS),
    *(f"standards/{page}.md" for page in STANDARDS),
]
# The status flags of the repository: each file carrying one is a row of the register.
STATUS_FLAG = re.compile(r"\[(PREVIEW|PUBLIC PREVIEW|PRIVATE PREVIEW|BETA|EXPERIMENTAL|STATUS UNCONFIRMED)\]")
# Generated or historical files repeat flags of their sources: the sources are in the register.
NOT_FLAG_SOURCES = ("docs/superpowers/", "docs/reference/", "tests/", "PROGRESS.md", ".cache/")
LINK_TARGET = re.compile(r"\]\(([^)#\s]+)")


class _MkDocsLoader(yaml.SafeLoader):
    """mkdocs.yml with its Python tags (!!python/name, !!python/object/apply) read as their names."""


_MkDocsLoader.add_multi_constructor("tag:yaml.org,2002:python/", lambda loader, suffix, node: f"python/{suffix}")


def mkdocs_config() -> dict:
    return yaml.load(MKDOCS_YML.read_text(encoding="utf-8"), Loader=_MkDocsLoader)  # a SafeLoader subclass


def nav_pages(nav: list | dict | str) -> list[str]:
    """Every page path of the nav, in order."""
    if isinstance(nav, str):
        return [nav]
    if isinstance(nav, dict):
        return [page for value in nav.values() for page in nav_pages(value)]
    return [page for item in nav for page in nav_pages(item)]


# --- the build -----------------------------------------------------------------------------------


def test_the_site_builds_strict(tmp_path):
    result = subprocess.run(
        [sys.executable, "-m", "mkdocs", "build", "--strict", "--site-dir", str(tmp_path / "site")],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "site" / "index.html").is_file()


def test_every_validation_fails_a_strict_build():
    # MkDocs defaults several checks to `info` (anchors, pages left out of the nav), which --strict
    # ignores: all at `warn`, so a broken anchor or a forgotten page fails CI.
    validation = mkdocs_config()["validation"]
    assert validation["nav"] == {"omitted_files": "warn", "not_found": "warn", "absolute_links": "warn"}
    assert validation["links"] == {
        "not_found": "warn",
        "anchors": "warn",
        "absolute_links": "warn",
        "unrecognized_links": "warn",
    }


def test_design_specs_and_the_hook_are_not_pages():
    config = mkdocs_config()
    excluded = config["exclude_docs"].split()
    assert "superpowers/" in excluded
    assert "hooks/" in excluded
    assert config["hooks"] == ["docs/hooks/repository.py"]
    assert not [page for page in nav_pages(config["nav"]) if page.startswith(("superpowers/", "hooks/"))]


# --- helpers -------------------------------------------------------------------------------------


def repository_pages() -> dict[str, str]:
    """Site path -> repository path of the READMEs rendered as pages (extra.repository.pages)."""
    return mkdocs_config()["extra"]["repository"]["pages"]


def page_text(site_path: str) -> str:
    """The Markdown of a page of the site, from docs/ or from its repository file."""
    source = repository_pages().get(site_path)
    path = REPO_ROOT / source if source else DOCS / site_path
    return path.read_text(encoding="utf-8")


def code_links(site_path: str, text: str) -> list[str]:
    """Repository paths outside docs/ that `text` (from the page `site_path`) links to: the code,
    resolved from the page's repository location as the hook resolves them."""
    source = repository_pages().get(site_path) or f"docs/{site_path}"
    resolved = (
        posixpath.normpath(posixpath.join(posixpath.dirname(source), target))
        for target in LINK_TARGET.findall(text)
        if "://" not in target
    )
    return [path for path in resolved if not path.startswith(("docs/", "../")) and path != "docs"]


def test_code_links_leave_docs_links_out():
    text = "[a](../how-to/add-source.md) [b](../../docs/index.md) [c](../../ci/README.md) [d](https://x.y/z)"
    assert code_links("decisions/compute.md", text) == ["ci/README.md"]


def section(text: str, heading: str) -> str:
    """The body of the `## heading` section (up to the next heading of level 1 or 2)."""
    match = re.search(rf"^## {re.escape(heading)}\s*\n(.*?)(?=^#{{1,2}} |\Z)", text, re.MULTILINE | re.DOTALL)
    return match.group(1) if match else ""


def tracked_files() -> list[str]:
    if shutil.which("git") is None:
        pytest.skip("git not found")
    result = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return [name for name in result.stdout.splitlines() if (REPO_ROOT / name).is_file()]


def justfile_recipes() -> set[str]:
    just = shutil.which("just")
    if just is None:
        pytest.skip("just not installed (uv sync installs rust-just)")
    result = subprocess.run([just, "--summary"], cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    return set(result.stdout.split())


# --- pages and nav -------------------------------------------------------------------------------


@pytest.mark.parametrize("page", REQUIRED_PAGES)
def test_the_design_pages_exist(page):
    assert (DOCS / page).is_file(), page


def test_every_page_is_in_the_nav_once():
    nav = nav_pages(mkdocs_config()["nav"])
    assert len(nav) == len(set(nav)), "a page appears twice in the nav"
    docs_pages = {
        p.relative_to(DOCS).as_posix()
        for p in DOCS.rglob("*.md")
        if not p.relative_to(DOCS).as_posix().startswith(("superpowers/", "hooks/"))
    }
    assert set(nav) == docs_pages | set(repository_pages())


def test_every_readme_is_a_page_of_the_site():
    readmes = {
        name
        for name in tracked_files()
        if name.endswith("README.md")
        and name != "README.md"
        and not name.startswith("templates/data-product/template/")
    }
    rendered = set(repository_pages().values())
    assert readmes - rendered == set(), "add each README to extra.repository.pages and the nav"
    for name in (
        "migration/cutover/checklist.md",
        "migration/cutover/runbook-template.md",
        "migration/inventory/wave-plan.md",
    ):
        assert name in rendered, name


# --- kinds of pages ------------------------------------------------------------------------------


@pytest.mark.parametrize("page", ARCHITECTURE)
def test_architecture_pages_have_a_diagram(page):
    assert "```mermaid" in page_text(f"architecture/{page}.md"), page


@pytest.mark.parametrize("page", DECISIONS)
def test_decision_guides_have_a_tree_a_comparison_and_the_choice_of_the_template(page):
    text = page_text(f"decisions/{page}.md")
    assert "```mermaid" in text, f"{page}: a decision tree (Mermaid flowchart)"
    assert re.search(r"^\| Option \| Use when \| Avoid when \| Status \|", text, re.MULTILINE), (
        f"{page}: a comparison table with the columns Option | Use when | Avoid when | Status"
    )
    in_template = section(text, "In this template")
    assert code_links(f"decisions/{page}.md", in_template), (
        f"{page}: 'In this template' links to the code that implements it"
    )


def test_the_decision_index_links_every_guide():
    index = page_text("decisions/index.md")
    for page in DECISIONS:
        assert f"]({page}.md" in index, page


@pytest.mark.parametrize("page", HOW_TO)
def test_how_tos_have_steps_and_a_check(page):
    text = page_text(f"how-to/{page}.md")
    assert re.search(r"^1\. ", section(text, "Steps"), re.MULTILINE), f"{page}: '## Steps' with a numbered list"
    assert section(text, "Verify").strip(), f"{page}: '## Verify' says how to check the result"


def test_the_how_to_index_links_every_guide():
    index = page_text("how-to/index.md")
    for page in HOW_TO:
        assert f"]({page}.md" in index, page


@pytest.mark.parametrize("page", PATTERNS)
def test_patterns_say_when_to_use_them_and_when_not(page):
    text = page_text(f"patterns/{page}.md").lower()
    assert "use when" in text and "avoid when" in text, page


def link_target(from_page: str, to_page: str) -> str:
    """The link a docs page writes to another page: a README page by its repository path (the hook
    resolves links from the page's repository location, so the link works on the Git host too)."""
    target = repository_pages().get(to_page) or f"docs/{to_page}"
    return posixpath.relpath(target, posixpath.dirname(f"docs/{from_page}"))


def test_link_targets_are_repository_paths():
    assert link_target("patterns/index.md", "patterns/s09-backfill.md") == "s09-backfill.md"
    assert (
        link_target("patterns/index.md", "patterns/s01-files.md")
        == "../../src/pipelines/s01_files_autoloader/README.md"
    )


def test_the_pattern_index_links_every_scenario():
    index = page_text("patterns/index.md")
    for page in PATTERNS:
        assert f"]({link_target('patterns/index.md', f'patterns/{page}.md')}" in index, page


@pytest.mark.parametrize(
    "page", [*(f"governance/{p}.md" for p in GOVERNANCE), *(f"operations/{p}.md" for p in OPERATIONS)]
)
def test_governance_and_operations_pages_link_to_the_code_they_describe(page):
    assert code_links(page, page_text(page)), f"{page}: link to the repository files that implement it"


def test_production_readiness_is_a_checklist():
    items = re.findall(r"^\s*- \[ \] ", page_text("standards/production-readiness.md"), re.MULTILINE)
    assert len(items) >= 15, "a task list of the checks before a product goes to prod"


# --- quickstart ----------------------------------------------------------------------------------


def test_the_quickstart_is_the_same_in_the_readme_and_on_the_site():
    readme = section((REPO_ROOT / "README.md").read_text(encoding="utf-8"), "Quickstart")
    index = section(page_text("index.md"), "Quickstart")
    assert index.strip(), "docs/index.md has a '## Quickstart' section"
    assert readme == index


def test_commands_in_the_docs_exist():
    """Every `ci/scripts/<file>` the docs name exists, and every `just <recipe>` is a recipe."""
    recipes = justfile_recipes()
    pages = [p for p in DOCS.rglob("*.md") if "superpowers" not in p.parts] + [REPO_ROOT / "README.md"]
    for path in pages:
        text = path.read_text(encoding="utf-8")
        for script in re.findall(r"\bci/scripts/([\w.-]+\.(?:sh|py))", text):
            assert (REPO_ROOT / "ci" / "scripts" / script).is_file(), f"{path.name}: ci/scripts/{script}"
        for recipe in re.findall(r"\bjust ([a-z][a-z-]*)", text):
            assert recipe in recipes, f"{path.name}: just {recipe} is not a recipe"


# --- reference -----------------------------------------------------------------------------------


def test_the_configuration_reference_covers_every_variable(script_module):
    reference = script_module("ci/scripts/config_reference.py")
    text = page_text("reference/configuration.md")
    for path in sorted((REPO_ROOT / "infra" / "layers").glob("*/variables.tf")):
        layer = section(text, "Terraform layer variables").split(f"### {path.parent.name}", 1)
        assert len(layer) == 2, f"{path.parent.name} has a section"
        body = layer[1].split("\n### ", 1)[0]
        for variable in reference.terraform_variables(path.read_text(encoding="utf-8")):
            assert f"| `{variable.name}` |" in body, f"{path.parent.name}: {variable.name}"
    shared = yaml.safe_load((REPO_ROOT / "bundles" / "_shared" / "variables.yml").read_text(encoding="utf-8"))
    for name in shared["variables"]:
        assert f"| `{name}` |" in section(text, "Bundle variables"), name


def _register_rows() -> list[dict[str, str]]:
    lines = [line for line in page_text("reference/feature-status.md").splitlines() if line.startswith("|")]
    header = [cell.strip() for cell in lines[0].strip("|").split("|")]
    assert header == ["Area", "Feature", "Status", "Used in", "Checked", "Source"]
    return [dict(zip(header, (c.strip() for c in line.strip("|").split("|")), strict=True)) for line in lines[2:]]


def test_every_register_row_has_a_status_a_date_and_a_source():
    rows = _register_rows()
    assert len(rows) >= 40
    for row in rows:
        assert row["Status"], row["Feature"]
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", row["Checked"]), row["Feature"]
        assert "https://" in row["Source"], row["Feature"]


def test_every_flagged_file_is_in_the_register():
    used_in = " ".join(row["Used in"] for row in _register_rows())
    flagged = []
    for name in tracked_files():
        if name.startswith(NOT_FLAG_SOURCES):
            continue
        try:
            text = (REPO_ROOT / name).read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        if STATUS_FLAG.search(text):
            flagged.append(name)
    assert flagged, "the repository flags preview features"
    missing = [name for name in flagged if name not in used_in]
    assert missing == [], "add these files to 'Used in' of their register rows"


def test_troubleshooting_quotes_the_scripts_error_messages_as_written():
    """`error: <message>` in the troubleshooting page: each part between … is in a ci/scripts file."""
    scripts = " ".join(p.read_text(encoding="utf-8") for p in (REPO_ROOT / "ci" / "scripts").glob("*.*"))
    quoted = re.findall(r"`error: ([^`]+)`", page_text("troubleshooting.md"))
    assert len(quoted) >= 5, "quote the error messages the entries explain"
    for message in quoted:
        for part in message.split("…"):
            assert part.strip() in scripts, f"not in ci/scripts: {part.strip()!r}"


def _checkov_skips() -> set[tuple[str, str]]:
    """(check id, repository path) of every inline Checkov skip in infra/."""
    skips = set()
    for path in sorted((REPO_ROOT / "infra").rglob("*.tf")):
        for check in re.findall(r"#checkov:skip=([A-Z0-9_]+):", path.read_text(encoding="utf-8")):
            skips.add((check, path.relative_to(REPO_ROOT).as_posix()))
    return skips


def test_every_security_exception_is_explained_once():
    """Each Checkov skip in infra/ is a row of the security exceptions page, and each row a skip."""
    text = page_text("reference/security-exceptions.md")
    rows = set(re.findall(r"^\| `([A-Z0-9_]+)` \| `([^`]+)` \|", text, re.MULTILINE))
    skips = _checkov_skips()
    assert skips, "infra/ has inline Checkov skips"
    assert skips - rows == set(), "explain these skips on docs/reference/security-exceptions.md"
    assert rows - skips == set(), "these rows name no skip in infra/: remove them"


# --- book ----------------------------------------------------------------------------------------

# The chapters of the book (docs/book/), in reading order. A chapter is added here when it is written.
BOOK = [
    "00-introduction",
    "01-big-picture",
    "02-repository-tour",
    "03-foundations",
    "04-infrastructure",
    "05-python-and-uv",
    "06-bundles",
    "07-shared-library",
    "08-ingestion",
    "09-transformation",
    "10-quality-backfill-reconciliation",
    "11-migration",
    "12-governance-security",
    "13-cicd-testing",
    "14-operations",
    "15-walkthroughs",
    "16-appendices",
]


def test_the_book_index_links_every_chapter_in_order():
    index = page_text("book/index.md")
    positions = [index.find(f"]({chapter}.md)") for chapter in BOOK]
    assert -1 not in positions, "docs/book/index.md links every chapter"
    assert positions == sorted(positions), "in reading order"


@pytest.mark.parametrize("chapter", BOOK)
def test_book_chapters_open_with_goals_and_close_with_takeaways(chapter):
    headings = re.findall(r"^## (.+)$", page_text(f"book/{chapter}.md"), re.MULTILINE)
    assert headings[0] == "What you'll learn", chapter
    assert headings[-1] == "Key takeaways", chapter
