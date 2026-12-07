#!/usr/bin/env bash
# The documentation site (mkdocs.yml), built as CI builds it: `mkdocs build --strict`, so a broken
# link or anchor, or a page left out of the nav, fails the build.
#
#   ci/scripts/docs.sh            # build into $SITE_DIR; without it, into a scratch folder (a check)
#   ci/scripts/docs.sh --serve    # preview with live reload on http://127.0.0.1:8000
#
# Needs uv; only the docs dependency group is installed (pyproject.toml), not Spark.
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

# Material prints its end-of-life notice (2027-05-05) on every build; the date and the successor
# are tracked in docs/reference/feature-status.md instead of every CI log.
export NO_MKDOCS_2_WARNING=1

case "$*" in
"")
  run uv run --frozen --only-group docs mkdocs build --strict --site-dir "${SITE_DIR:-$CI_TMP/site}"
  ;;
--serve)
  run uv run --frozen --only-group docs mkdocs serve --strict
  ;;
*) usage "docs.sh [--serve]" ;;
esac
