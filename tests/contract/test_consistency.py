"""Values that must agree across Terraform, the bundles and the template (design §12, Phase 8).

Each test names a rule that one file states and another relies on; a mismatch only shows up on a
workspace (a refused tag, a domain code the template accepts and Terraform rejects).
The tfvars are read as text: `terraform fmt` fixes their layout (two-space indents, `key = {` blocks).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
ENVS = REPO_ROOT / "infra" / "envs"
LAYER30 = "30-databricks-workspace.tfvars"


def tfvars_block(text: str, name: str) -> str:
    """The body of the block `name = { ... }`, found by matching braces.

    Braces and `#` inside a string do not count, and a comment runs to the end of its line.
    `name` may carry leading spaces to find a nested block (`"  domain"`).
    """
    match = re.search(rf"^{re.escape(name)}\s*=\s*\{{", text, re.MULTILINE)
    assert match, f"no block {name}"
    depth, start, quoted, comment = 1, match.end(), False, False
    for index in range(start, len(text)):
        char = text[index]
        if comment:
            comment = char != "\n"
        elif quoted:
            quoted = char not in '"\n'
        elif char == '"':
            quoted = True
        elif char == "#":
            comment = True
        elif char in "{}":
            depth += 1 if char == "{" else -1
            if depth == 0:
                return text[start:index]
    raise AssertionError(f"unbalanced block {name}")


def domain_keys(text: str) -> set[str]:
    """The keys of the top-level `domains` map: the lines `  <key> = {` at the first indent."""
    # `terraform fmt` aligns the `=` of neighbouring lines, so the key may be followed by spaces.
    return set(re.findall(r'^  "?([a-z][a-z0-9_]*)"?\s*= \{', tfvars_block(text, "domains"), re.MULTILINE))


def test_tfvars_helpers_read_blocks_and_keys():
    text = "domains = {\n  a = {\n    x = { y = 1 } # }\n  }\n  b_2 = {}\n}\nother = {}\n"
    assert domain_keys(text) == {"a", "b_2"}
    nested = 'tags = {\n  domain = {\n    values = ["a", "b"]\n  }\n}\n'
    assert '"a"' in tfvars_block(tfvars_block(nested, "tags"), "  domain")


def test_tfvars_helpers_ignore_braces_and_hashes_inside_strings():
    text = (
        'domains = {\n  a = {\n    comment = "Issue #4 {x}"\n  }\n'
        '  "b_2"   = {\n    comment = "}"\n  }\n  c = {}\n}\nother = {}\n'
    )
    assert domain_keys(text) == {"a", "b_2", "c"}


def _layer30_files() -> list[Path]:
    return sorted(ENVS.glob(f"*/{LAYER30}"))


def _managing_environment() -> Path:
    managing = [
        path
        for path in _layer30_files()
        if re.search(r"^manage_shared_objects\s*=\s*true", path.read_text(encoding="utf-8"), re.MULTILINE)
    ]
    assert len(managing) == 1, "exactly one environment manages the metastore-wide objects"
    return managing[0]


def test_every_domain_is_an_allowed_value_of_the_governed_domain_tag():
    # Governed tags are account-wide: the managing environment's policy must allow every domain
    # that any environment's catalogs are tagged with (uc-domain tags each catalog domain=<key>).
    policy = tfvars_block(_managing_environment().read_text(encoding="utf-8"), "governed_tags")
    values = re.search(r"^\s*values\s*=\s*\[([^\]]*)\]", tfvars_block(policy, "  domain"), re.MULTILINE)
    assert values, "the governed domain tag lists its values"
    allowed = set(re.findall(r'"([a-z0-9_]+)"', values.group(1)))
    domains = set().union(*(domain_keys(path.read_text(encoding="utf-8")) for path in _layer30_files()))
    assert domains - allowed == set(), "add these domains to governed_tags.domain.values (prod)"


def test_template_domain_codes_are_codes_terraform_accepts():
    schema_path = REPO_ROOT / "templates" / "data-product" / "databricks_template_schema.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    module = (REPO_ROOT / "infra" / "modules" / "workspace" / "uc-domain" / "variables.tf").read_text(encoding="utf-8")
    found = re.search(r'regex\("(\^\[a-z\]\[a-z0-9_\]\{1,\d+\}\$)", var\.domain\)', module)
    assert found, "uc-domain validates var.domain with a regex"
    assert schema["properties"]["domain"]["pattern"] == found.group(1)


def test_the_environment_that_grants_system_tables_lists_the_other_environments_readers():
    # System-table grants are metastore-wide and made only where manage_shared_objects = true, so the
    # identities that run the observability views in the other environments are listed there: the
    # platform admins and one entry each for the test run SP, the dev deploy SP and the dev engineers.
    text = _managing_environment().read_text(encoding="utf-8")
    readers = re.search(r"^system_table_readers\s*=\s*\[(.*?)\n\]", text, re.MULTILINE | re.DOTALL)
    assert readers, "the managing environment declares system_table_readers"
    entries = re.findall(r'^\s*"([^"]+)"', readers.group(1), re.MULTILINE)
    comments = re.findall(r"#\s*(.+)$", readers.group(1), re.MULTILINE)
    assert len(entries) >= 4, "platform admins, the test run SP, the dev deploy SP, the dev engineers' group"
    for who in ("test run SP", "dev deploy SP", "engineers"):
        assert any(who in comment for comment in comments), f"say which entry is the {who}"
