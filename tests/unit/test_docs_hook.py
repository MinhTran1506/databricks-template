"""docs/hooks/repository.py: repository READMEs as site pages, repository links that work on the site.

The pages under docs/ and the READMEs next to the code link to repository files with repository-
relative paths, so the links work when browsing the repository. The hook keeps them working on the
site: a link to a page of the site becomes a link to that page, any other repository file a link to
the repository (extra.repository.file_url) or, without one, its path as code; a link to nothing fails
the build. Code is never rewritten.
"""

from __future__ import annotations

import importlib.util
import textwrap
from pathlib import Path

import pytest
import yaml
from mkdocs.commands.build import build
from mkdocs.config import load_config
from mkdocs.exceptions import Abort
from mkdocs.structure.files import InclusionLevel

REPO_ROOT = Path(__file__).resolve().parents[2]
HOOK = REPO_ROOT / "docs" / "hooks" / "repository.py"

_spec = importlib.util.spec_from_file_location("docs_repository_hook", HOOK)
assert _spec is not None and _spec.loader is not None
hook = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hook)

# A small repository: repository path -> source path on the site, for every file the site has.
SITE = {
    "docs/index.md": "index.md",
    "docs/migration/adf-mapping.md": "migration/adf-mapping.md",
    "docs/img/flow.png": "img/flow.png",
    "migration/adf/README.md": "migration/toolkit/adf.md",
    "src/pipelines/s06_silver/README.md": "patterns/s06-silver.md",
}
FILES = {
    *SITE,
    "migration/adf/examples/pl_orders.json",
    "migration/adf/examples/pl orders v2.json",
    "src/pipelines/s06_silver/transformations/silver.py",
    "bundles/reference/databricks.yml",
    "docs/superpowers/specs/design.md",
    "docs/hooks/repository.py",
}
FILE_URL = "https://git.example/repo/blob/main/{path}"


def _exists(path: str) -> bool:
    return path == "" or path in FILES or any(name.startswith(f"{path}/") for name in FILES)


def rewrite(
    markdown: str,
    page: str = "docs/migration/adf-mapping.md",
    src_uri: str = "migration/adf-mapping.md",
    file_url: str = "",
) -> str:
    return hook.rewrite_links(
        markdown,
        page_repo_path=page,
        page_src_uri=src_uri,
        site_files=SITE,
        file_url=file_url,
        exists=_exists,
    )


README_PAGE = {"page": "migration/adf/README.md", "src_uri": "migration/toolkit/adf.md"}


# --- links to pages of the site ------------------------------------------------------------------


def test_a_link_between_docs_pages_stays_as_written():
    assert rewrite("See [home](../index.md).") == "See [home](../index.md)."


def test_a_docs_page_links_to_a_repository_page_on_the_site_with_its_anchor():
    text = "[toolkit](../../migration/adf/README.md#4-the-hybrid-phase)"
    assert rewrite(text) == "[toolkit](toolkit/adf.md#4-the-hybrid-phase)"


def test_a_repository_page_links_to_other_pages_relative_to_its_place_on_the_site():
    text = "[silver](../../src/pipelines/s06_silver/README.md) and [guide](../../docs/migration/adf-mapping.md)"
    assert rewrite(text, **README_PAGE) == "[silver](../../patterns/s06-silver.md) and [guide](../adf-mapping.md)"


def test_a_folder_whose_readme_is_a_page_links_to_that_page():
    assert rewrite("[silver](../../src/pipelines/s06_silver/)") == "[silver](../patterns/s06-silver.md)"


def test_a_link_from_the_repository_root_resolves_like_on_the_git_host():
    assert rewrite("[silver](/src/pipelines/s06_silver/README.md)") == "[silver](../patterns/s06-silver.md)"


def test_a_link_title_is_kept():
    text = '[toolkit](../../migration/adf/README.md "The toolkit")'
    assert rewrite(text) == '[toolkit](toolkit/adf.md "The toolkit")'


def test_an_image_of_the_site_stays_an_image():
    assert rewrite("![flow](../img/flow.png)") == "![flow](../img/flow.png)"


# --- links to other repository files -------------------------------------------------------------


def test_without_a_repository_url_a_file_link_becomes_its_path_as_code():
    text = "[the pipeline](../../migration/adf/examples/pl_orders.json)"
    assert rewrite(text) == "the pipeline (`migration/adf/examples/pl_orders.json`)"


def test_a_link_named_after_its_file_becomes_only_the_path():
    text = "[`pl_orders.json`](../../migration/adf/examples/pl_orders.json)"
    assert rewrite(text) == "`migration/adf/examples/pl_orders.json`"


def test_a_folder_without_a_page_becomes_its_path_as_code():
    assert rewrite("[reference bundle](../../bundles/reference)") == "reference bundle (`bundles/reference`)"


def test_with_a_repository_url_a_file_link_points_to_the_repository_with_its_anchor():
    text = "[the job](../../bundles/reference/databricks.yml#L10)"
    expected = "[the job](https://git.example/repo/blob/main/bundles/reference/databricks.yml#L10)"
    assert rewrite(text, file_url=FILE_URL) == expected


def test_an_encoded_path_is_decoded_to_find_the_file():
    text = "[v2](../../migration/adf/examples/pl%20orders%20v2.json)"
    assert rewrite(text) == "v2 (`migration/adf/examples/pl orders v2.json`)"


def test_a_repository_url_encodes_the_path_again():
    text = "[v2](../../migration/adf/examples/pl%20orders%20v2.json)"
    expected = "[v2](https://git.example/repo/blob/main/migration/adf/examples/pl%20orders%20v2.json)"
    assert rewrite(text, file_url=FILE_URL) == expected


def test_files_kept_out_of_the_site_are_repository_files():
    assert rewrite("[design](../superpowers/specs/design.md)") == "design (`docs/superpowers/specs/design.md`)"


# --- left alone ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "[docs](https://docs.databricks.com/aws/en/dev-tools/bundles/)",
        "[mail](mailto:platform@example.com)",
        "[later](#verify)",
        "Inline `[not a link](../../missing.md)` code.",
        "Double ``[x](../../missing.md) with ` inside`` code.",
    ],
)
def test_urls_anchors_and_inline_code_stay_as_written(text):
    assert rewrite(text) == text


def test_fenced_code_blocks_stay_as_written():
    text = textwrap.dedent(
        """\
        Before [home](../index.md).

        ```markdown
        [missing](../../missing.md)
        ```

        1. In a list:

           ~~~text
           [missing](../../missing.md)
           ~~~

        After [toolkit](../../migration/adf/README.md).
        """
    )
    expected = text.replace("(../../migration/adf/README.md)", "(toolkit/adf.md)")
    assert rewrite(text) == expected


def test_inline_code_at_the_start_of_a_line_is_not_a_fence():
    # CommonMark: the info string of a backtick fence cannot contain a backtick.
    text = "```x``` is inline code.\n\n[toolkit](../../migration/adf/README.md)\n"
    assert rewrite(text) == text.replace("(../../migration/adf/README.md)", "(toolkit/adf.md)")


# --- the hook's events ---------------------------------------------------------------------------


class _File:
    def __init__(self, abs_src_path: Path, src_uri: str) -> None:
        self.abs_src_path = str(abs_src_path)
        self.src_uri = src_uri
        self.inclusion = InclusionLevel.INCLUDED


def test_the_repository_map_is_built_once_per_build(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "index.md").write_bytes(b"# Home\n")
    files = [_File(tmp_path / "docs" / "index.md", "index.md"), _File(tmp_path.parent / "theme.css", "theme.css")]
    first = hook.site_files(files, tmp_path)
    assert first == {"docs/index.md": "index.md"}  # theme assets outside the repository are left out
    assert hook.site_files(files, tmp_path) is first  # the other pages of the same build reuse it
    assert hook.site_files(list(files), tmp_path) is not first  # a new build (new Files) builds it again


def test_serve_watches_the_repository_pages(tmp_path):
    config = _project(tmp_path, {"notes.md": "notes/README.md"}, ["index.md", "notes.md"])

    class Server:
        def __init__(self) -> None:
            self.watched: list[str] = []

        def watch(self, path: str) -> None:
            self.watched.append(path)

    server = Server()
    assert hook.on_serve(server, config=load_config(config_file=str(config)), builder=None) is server
    assert server.watched == [str(tmp_path / "notes" / "README.md")]


# --- broken links fail the build -----------------------------------------------------------------


def test_a_link_to_nothing_fails_with_the_page_and_the_target():
    with pytest.raises(hook.LinkError, match=r"docs/migration/adf-mapping\.md.*\.\./\.\./migration/adf/nothing\.md"):
        rewrite("[x](../../migration/adf/nothing.md)")


def test_a_link_out_of_the_repository_fails():
    with pytest.raises(hook.LinkError, match="outside the repository"):
        rewrite("[x](../../../elsewhere/README.md)")


def test_an_image_that_is_not_part_of_the_site_fails():
    with pytest.raises(hook.LinkError, match="image"):
        rewrite("![plan](../../migration/adf/examples/pl_orders.json)")


# --- the hook in a MkDocs build ------------------------------------------------------------------


def _project(tmp_path: Path, pages: dict[str, str], nav: list) -> Path:
    """A repository with docs/index.md and notes/README.md, built with the hook; returns mkdocs.yml."""
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "index.md").write_bytes(b"# Home\n\nRead [the notes](../notes/README.md#usage).\n")
    (tmp_path / "notes").mkdir()
    (tmp_path / "notes" / "README.md").write_bytes(
        b"# Notes\n\n## Usage\n\nBack [home](../docs/index.md), the [script](run.sh).\n"
    )
    (tmp_path / "notes" / "run.sh").write_bytes(b"echo\n")
    config = {
        "site_name": "Test",
        "theme": {"name": "mkdocs"},
        "hooks": [str(HOOK)],
        "nav": nav,
        "extra": {"repository": {"file_url": "", "pages": pages}},
        "validation": {
            "nav": {"omitted_files": "warn", "not_found": "warn", "absolute_links": "warn"},
            "links": {"not_found": "warn", "anchors": "warn", "absolute_links": "warn", "unrecognized_links": "warn"},
        },
    }
    path = tmp_path / "mkdocs.yml"
    path.write_bytes(yaml.safe_dump(config).encode())
    return path


def _build(config_file: Path) -> Path:
    site = config_file.parent / "site"
    build(load_config(config_file=str(config_file), site_dir=str(site), strict=True))
    return site


def test_a_repository_page_is_built_with_its_links_working(tmp_path):
    config = _project(tmp_path, {"notes.md": "notes/README.md"}, ["index.md", "notes.md"])
    site = _build(config)
    home = (site / "index.html").read_text(encoding="utf-8")
    notes = (site / "notes" / "index.html").read_text(encoding="utf-8")
    assert 'href="notes/#usage"' in home
    assert 'href="../"' in notes
    assert "<code>notes/run.sh</code>" in notes


def _build_fails(config_file: Path, caplog: pytest.LogCaptureFixture) -> str:
    """Build, expect MkDocs to abort (it logs a hook's error, then aborts) and return the log."""
    with pytest.raises(Abort):
        _build(config_file)
    return caplog.text


def test_a_missing_repository_page_fails_the_build(tmp_path, caplog):
    config = _project(tmp_path, {"notes.md": "notes/MISSING.md"}, ["index.md", "notes.md"])
    assert "notes/MISSING.md is not a Markdown file" in _build_fails(config, caplog)


def test_a_repository_page_may_not_replace_a_docs_page(tmp_path, caplog):
    config = _project(tmp_path, {"index.md": "notes/README.md"}, ["index.md"])
    assert "index.md is already a page" in _build_fails(config, caplog)


def test_a_broken_link_fails_the_build(tmp_path, caplog):
    config = _project(tmp_path, {"notes.md": "notes/README.md"}, ["index.md", "notes.md"])
    (tmp_path / "notes" / "run.sh").unlink()
    assert "notes/README.md: link 'run.sh' points to notes/run.sh, which does not exist" in _build_fails(config, caplog)
