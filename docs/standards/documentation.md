# Documentation standard

Documentation is part of the change it describes: a pull request that changes behavior updates the
text that explains it, and the strict site build fails on a broken link before a reader finds it.
Each topic has one text, written where its code lives.

## Where a text lives

| Text | Lives in | On the site |
|---|---|---|
| what a folder contains, how to use and change it | the folder's `README.md` (a bundle, a pipeline, a script folder, a Terraform area) | a page, listed in `extra.repository.pages` of [mkdocs.yml](../../mkdocs.yml) and rendered from the file |
| what spans several folders: architecture, decision guides, how-tos, governance, operations, standards, migration guides, reference | `docs/` | the page itself |
| why something is built the way it is, at the level of one setting | a comment next to the setting (YAML, HCL, SQL, Python) | not published |
| design specs and implementation plans | `docs/superpowers/` | not published (`exclude_docs`); the history of decisions, not documentation |

READMEs are never copied into `docs/`: two copies drift. The hook
[docs/hooks/repository.py](../../docs/hooks/repository.py) renders each listed README as a page and
fixes its links for the site. `docs/superpowers/` is the record of how the template was designed:
pages may cite "design §5" in prose, but they describe what the repository does today, and
[PROGRESS.md](../../PROGRESS.md) overrides the design where they differ.

## Links

- **To a repository file**: its repository-relative path from the page's location, as the Git host
  renders it: from `docs/operations/runbooks.md`, `../../ci/scripts/lib.sh`. On the site the hook
  turns a link to a README that is a page into a site link, and any other file into its path as
  code (or a Git host link when `extra.repository.file_url` is set). A link to a file that does not
  exist fails the build.
- **To another page in `docs/`**: relative within `docs/`, e.g. `../how-to/add-source.md`.
- **Anchors** are GitHub-style (lower case, spaces to hyphens, punctuation dropped:
  `## Use when / avoid when` is `#use-when--avoid-when`), so a link with an anchor works on the Git
  host and on the site. MkDocs checks every anchor.
- **External links** go to official documentation only (Databricks and Microsoft Learn, the
  Terraform registry, GitHub docs, a tool's own documentation), over `https://`.

## Content

- Describe what the repository does and link to where it does it. Commands must exist: the
  justfile's recipes (`uv run just <recipe>`), the scripts in `ci/scripts/`, current Databricks CLI
  commands. A contract test checks every recipe and script a page names.
- **The recommended option first**, then the alternative: why not, and when it is right.
- **Current names only**: Declarative Automation Bundles, Lakeflow Jobs, Lakeflow Spark Declarative
  Pipelines (`from pyspark import pipelines as dp`, `AUTO CDC`), Lakeflow Connect, Unity Catalog. A
  legacy name appears only as "formerly …".
- **Never a real value**: no secrets, tokens, workspace URLs, IDs, IP addresses or company names.
  Company values are `<<FILL_ME>>`, always in backticks (a bare one disappears in HTML), and so is
  any placeholder in angle brackets such as `<env>_<domain>`. Commands never pick a Databricks
  profile: they say `--profile <your-profile>`.
- **Error messages** quoted in [troubleshooting](../troubleshooting.md) are copied from the scripts;
  a contract test compares them.

## Status flags and the register

A feature that is not generally available is flagged where a file uses or describes it, with one of
the repository's flags: PREVIEW, PUBLIC PREVIEW, PRIVATE PREVIEW, BETA, EXPERIMENTAL or STATUS
UNCONFIRMED, written in capitals inside square brackets. GA features carry no flag. Never invent a
status: take it from the official documentation.

Every file that carries a flag is listed in the "Used in" column of its row in the
[feature status register](../reference/feature-status.md), with the status, the date it was
checked and the official page that says so. The contract test `test_every_flagged_file_is_in_the_register`
fails for a flagged file that no row names. Adding a flag means adding the file to its row (or a
new row); a status that changes is updated in the row and in every file the row lists.

## The configuration reference is generated

[docs/reference/configuration.md](../reference/configuration.md) lists every Terraform layer
variable, bundle variable, template prompt, configuration schema field, tool version and
`<<FILL_ME>>` value, read from the files that define them. Never edit it by hand. A change to any of
those files regenerates it in the same pull request:

```bash
uv run python ci/scripts/config_reference.py --write
```

`lint.sh` runs `config_reference.py --check` and fails while the committed page is stale.

## Build and preview

```bash
uv run just docs        # mkdocs build --strict, as CI builds it
uv run just docs-serve  # preview with live reload on http://127.0.0.1:8000
```

The build ([docs.sh](../../ci/scripts/docs.sh)) is strict and every MkDocs check is at `warn`: a
broken link or anchor, a page missing from the nav or a repository link to nothing fails it. CI
runs it on every pull request and every commit on `main` (`docs.yml` on GitHub, the `docs` job of
the Azure DevOps `ci` pipeline). The site's structure is tested too
([test_docs.py](../../tests/contract/test_docs.py)): decision guides have a decision tree and a
comparison table, how-tos a numbered `## Steps` and a `## Verify`, patterns say when to use them
and when not, and the quickstart of `README.md` and `docs/index.md` is the same text.

## Style

- US English, concise and technical; short paragraphs, tables for comparisons and settings; no
  marketing, no emojis.
- One `#` heading per page; sentence-case headings.
- Prose wraps at 100 characters (tables and long links may run over); files use LF line endings and
  end with one newline.
- Admonitions (`!!! note`, `!!! warning`) sparingly, for what a reader must not miss.

## Diagrams

Mermaid in ```` ```mermaid ```` blocks, which the site and GitHub both render: `flowchart TD` or
`flowchart LR`, a few nodes, labels quoted when they contain punctuation
(`A["Streaming table (ST)"]`). A diagram shows a flow or a decision; a list of facts is a table.

## Add a page

1. Create the file in its section of `docs/` (for a folder's own documentation, write its
   `README.md` instead).
2. Add it to `nav` in [mkdocs.yml](../../mkdocs.yml), once. A page missing from the nav fails the
   build.
3. A new README: add `<site path>: <repository path>` to `extra.repository.pages` and the site path
   to the nav. Every README of the repository is a page (a contract test checks it), except the root
   `README.md`, whose quickstart `docs/index.md` repeats, and the template sources under
   `templates/data-product/template/`. A new data product's README is one of these.
4. Link it from its section's index page.
5. Run `uv run just docs` and `uv run --frozen pytest tests/contract/test_docs.py -q`.
