"""MkDocs hook (mkdocs.yml `hooks:`): repository READMEs as site pages, repository links that work on the site.

One source of truth per topic: the READMEs next to the code stay there and are rendered into the site
(`extra.repository.pages`, site path -> repository path) instead of being copied into docs/. Pages
link to repository files with repository-relative paths, as the repository's Git host renders them
(`../../migration/adf/README.md`), so every link works when browsing the repository. On the site the
hook rewrites each such link:

- to a page or file of the site: a link to it, relative to the current page (MkDocs then checks the
  target and its anchor, `validation` in mkdocs.yml); a folder whose README is a page links to that
  page, as the Git host shows a folder's README;
- to any other repository file or folder: a link to it on the Git host (`extra.repository.file_url`,
  a URL with `{path}`) or, when that is empty, its repository path as code;
- to nothing, or outside the repository: the build fails, naming the page and the link.

Absolute URLs, in-page anchors and everything inside code (fenced blocks, inline code) stay as
written. Images must be part of the site: a picture cannot fall back to a path.

Link forms the hook does not read stay as written, and MkDocs' own validation then fails the build
on them, naming the raw repository path: nested brackets deeper than one level in the link text,
`<...>` targets, parentheses in a path, titles in single quotes or parentheses, and reference-style
links. Raw HTML (`<a href>`, `<img src>`) is neither rewritten nor checked: write Markdown links. A
link inside an indented (four-space) code block or an HTML comment is read as a link.
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from urllib.parse import quote, unquote

from mkdocs.config.defaults import MkDocsConfig
from mkdocs.exceptions import PluginError
from mkdocs.livereload import LiveReloadServer
from mkdocs.structure.files import File, Files
from mkdocs.structure.pages import Page


class LinkError(ValueError):
    """A link of a page points to nothing, or outside the repository."""


# A fence opens with three or more backticks or tildes, indented (inside a list) or not, and closes
# with at least as many of the same character (CommonMark). A backtick fence's info string holds no
# backtick: "```x``` text" at the start of a line is inline code, not a fence.
_FENCE = re.compile(r"^[ \t]*(?P<fence>`{3,}(?![^\n]*`)|~{3,})")
# Inline code first, so a link inside code is never seen as a link; then [text](target "title").
# Link text may hold one level of brackets and inline code (`[`x`](...)`).
_TOKEN = re.compile(
    r"(?P<code>(?P<ticks>`+).+?(?<!`)(?P=ticks)(?!`))"
    r"|(?P<link>(?P<image>!?)\[(?P<text>(?:[^\[\]]|\[[^\[\]]*\])*)\]"
    r"\((?P<target>[^()\s]+)(?P<title>\s+\"[^\"]*\")?\))",
    re.DOTALL,
)
_URL = re.compile(r"^(?:[A-Za-z][A-Za-z0-9+.-]*:|//)")


def rewrite_links(
    markdown: str,
    *,
    page_repo_path: str,
    page_src_uri: str,
    site_files: Mapping[str, str],
    file_url: str,
    exists: Callable[[str], bool],
) -> str:
    """Rewrite the repository links of one page (rules in the module docstring).

    page_repo_path: the page's file in the repository ("docs/migration/adf-mapping.md",
    "migration/adf/README.md"); page_src_uri: its path on the site ("migration/adf-mapping.md");
    site_files: repository path -> site path of every file of the site; file_url: "" or a URL with
    `{path}`; exists: whether a repository path (file or folder, "" is the root) exists.
    Raises LinkError for a link to nothing, outside the repository, or an image not on the site.
    """

    def replace(match: re.Match[str]) -> str:
        if match.group("code") is not None:
            return match.group(0)
        return _rewrite_link(match, page_repo_path, page_src_uri, site_files, file_url, exists)

    out: list[str] = []
    text: list[str] = []
    fence: str | None = None
    for line in markdown.splitlines(keepends=True):
        opener = _FENCE.match(line)
        if fence is None:
            if opener:
                out.append(_TOKEN.sub(replace, "".join(text)))
                text = []
                fence = opener.group("fence")
                out.append(line)
            else:
                text.append(line)
            continue
        out.append(line)
        # A closing fence: the same character, at least as long, and no info string after it.
        closes = opener and opener.group("fence")[0] == fence[0] and len(opener.group("fence")) >= len(fence)
        if closes and not line.strip().lstrip(fence[0]):
            fence = None
    out.append(_TOKEN.sub(replace, "".join(text)))
    return "".join(out)


def _rewrite_link(
    match: re.Match[str],
    page_repo_path: str,
    page_src_uri: str,
    site_files: Mapping[str, str],
    file_url: str,
    exists: Callable[[str], bool],
) -> str:
    target = match.group("target")
    if target.startswith("#") or _URL.match(target):
        return match.group(0)
    path, _, anchor = target.partition("#")
    path = unquote(path)
    if path.startswith("/"):  # from the repository root, as the Git host resolves it
        resolved = posixpath.normpath(path.lstrip("/") or ".")
    else:
        resolved = posixpath.normpath(posixpath.join(posixpath.dirname(page_repo_path), path))
    if resolved == ".." or resolved.startswith("../"):
        raise LinkError(f"{page_repo_path}: link '{target}' points outside the repository")
    resolved = "" if resolved == "." else resolved
    fragment = f"#{anchor}" if anchor else ""
    title = match.group("title") or ""
    text = match.group("text")
    is_image = bool(match.group("image"))

    site_path = site_files.get(resolved) or site_files.get(posixpath.join(resolved, "README.md"))
    if site_path is not None:
        relative = posixpath.relpath(site_path, posixpath.dirname(page_src_uri) or ".")
        return f"{match.group('image')}[{text}]({relative}{fragment}{title})"
    if not exists(resolved):
        raise LinkError(f"{page_repo_path}: link '{target}' points to {resolved or 'the root'}, which does not exist")
    if is_image:
        raise LinkError(f"{page_repo_path}: image '{target}' is not part of the site (docs/ or extra.repository.pages)")
    shown = resolved or "."
    if file_url:
        # The path was decoded to find the file: encode it again for the URL (spaces, #, ?).
        return f"[{text}]({file_url.format(path=quote(resolved, safe='/'))}{fragment}{title})"
    if text.strip("` ") in {shown, path, posixpath.basename(resolved)}:
        return f"`{shown}`"
    return f"{text} (`{shown}`)"


# --- MkDocs events ---------------------------------------------------------------------------------


def _repo_root(config: MkDocsConfig) -> Path:
    return Path(config.config_file_path).resolve().parent


def _settings(config: MkDocsConfig) -> tuple[str, dict[str, str]]:
    settings = config.extra.get("repository") or {}
    file_url = settings.get("file_url") or ""
    pages = settings.get("pages") or {}
    if not isinstance(file_url, str) or (file_url and "{path}" not in file_url):
        raise PluginError("extra.repository.file_url: a URL with {path}, or empty")
    if not isinstance(pages, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in pages.items()):
        raise PluginError("extra.repository.pages: a mapping of site path to repository path")
    return file_url, pages


def on_files(files: Files, *, config: MkDocsConfig) -> Files:
    """Add each repository page (extra.repository.pages) to the site, backed by its repository file."""
    repo_root = _repo_root(config)
    _, pages = _settings(config)
    for src_uri, repo_path in pages.items():
        source = repo_root / repo_path
        if not src_uri.endswith(".md") or not source.is_file():
            raise PluginError(
                f"extra.repository.pages: {src_uri}: {repo_path} is not a Markdown file of the repository"
            )
        if files.get_file_from_path(src_uri) is not None:
            raise PluginError(f"extra.repository.pages: {src_uri} is already a page of {config.docs_dir}")
        files.append(File.generated(config, src_uri, abs_src_path=str(source)))
    return files


# The map of the build in progress: (its Files, repository root, map). One build has one Files
# object, so every page of the build reuses the map; `mkdocs serve` starts each rebuild with new Files.
_SITE_FILES: list[tuple[Iterable[File], Path, dict[str, str]]] = []


def site_files(files: Iterable[File], repo_root: Path) -> dict[str, str]:
    """Repository path -> site path of every file of the site, built once per build."""
    if _SITE_FILES and _SITE_FILES[0][0] is files and _SITE_FILES[0][1] == repo_root:
        return _SITE_FILES[0][2]
    mapping: dict[str, str] = {}
    for file in files:
        if file.inclusion.is_excluded() or not file.abs_src_path:
            continue
        source = Path(file.abs_src_path).resolve()
        if source.is_relative_to(repo_root):  # theme assets live outside the repository
            mapping[source.relative_to(repo_root).as_posix()] = file.src_uri
    _SITE_FILES[:] = [(files, repo_root, mapping)]
    return mapping


def on_page_markdown(markdown: str, *, page: Page, config: MkDocsConfig, files: Files) -> str:
    """Rewrite the page's repository links before MkDocs renders and validates them."""
    repo_root = _repo_root(config)
    file_url, _ = _settings(config)
    page_repo_path = Path(page.file.abs_src_path or "").resolve().relative_to(repo_root).as_posix()
    try:
        return rewrite_links(
            markdown,
            page_repo_path=page_repo_path,
            page_src_uri=page.file.src_uri,
            site_files=site_files(files, repo_root),
            file_url=file_url,
            exists=lambda path: (repo_root / path).exists(),
        )
    except LinkError as error:
        raise PluginError(str(error)) from error


def on_serve(server: LiveReloadServer, *, config: MkDocsConfig, builder: Callable[..., None]) -> LiveReloadServer:
    """`mkdocs serve` watches docs_dir only: also reload when a repository page (a README) changes."""
    repo_root = _repo_root(config)
    _, pages = _settings(config)
    for repo_path in pages.values():
        server.watch(str(repo_root / repo_path))
    return server
