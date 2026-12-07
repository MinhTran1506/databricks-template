"""ci/scripts/config_reference.py: the configuration reference, generated from the files that define it.

The page (docs/reference/configuration.md) lists every setting with its type, default and
description as written in its source: Terraform layer variables, bundle variables and their target
values, the data product template's prompts, the configuration file schemas, the tool versions, the
CI settings and the `<<FILL_ME>>` placeholders. `--check` fails when the committed page is stale.
"""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
PAGE = REPO_ROOT / "docs" / "reference" / "configuration.md"


@pytest.fixture(scope="module")
def ref(script_module):
    return script_module("ci/scripts/config_reference.py")


# --- Terraform variables -------------------------------------------------------------------------

VARIABLES_TF = textwrap.dedent(
    """\
    # A comment with a brace { that is not a block.
    variable "subscription_id" {
      description = "Azure subscription of this environment. <<FILL_ME>>"
      type        = string
    }

    variable "instance" {
      description = "Instance number."
      type        = string
      default     = "001"
    }

    variable "domains" {
      description = <<-EOT
        Domains of the workspace, one catalog each:
        key = domain code.
      EOT
      type = map(object({
        engineers_group = string # the group that builds products
        sources         = optional(list(string), [])
        ci_reads        = optional(bool, false)
      }))
      default = {}

      validation {
        condition     = alltrue([for k, v in var.domains : can(regex("^[a-z]", k))])
        error_message = "Domain codes start with a letter: {x}."
      }
    }

    variable "client_secret" {
      description = "Not used by CI (OIDC); \\"quoted\\" text."
      type        = string
      sensitive   = true
      default     = null
    }
    variable "one_line" { type = number }
    """
)


def test_terraform_variables_are_read_as_written(ref):
    variables = {v.name: v for v in ref.terraform_variables(VARIABLES_TF)}
    assert list(variables) == ["subscription_id", "instance", "domains", "client_secret", "one_line"]

    subscription = variables["subscription_id"]
    assert subscription.type == "string"
    assert subscription.default is None and subscription.required
    assert subscription.description == "Azure subscription of this environment. <<FILL_ME>>"

    assert variables["instance"].default == '"001"' and not variables["instance"].required


def test_heredoc_descriptions_and_multi_line_types_without_comments(ref):
    domains = next(v for v in ref.terraform_variables(VARIABLES_TF) if v.name == "domains")
    assert domains.description == "Domains of the workspace, one catalog each: key = domain code."
    assert domains.type == (
        "map(object({ engineers_group = string sources = optional(list(string), []) ci_reads = optional(bool, false) }))"
    )
    assert domains.default == "{}"


def test_sensitive_values_and_one_line_blocks(ref):
    variables = {v.name: v for v in ref.terraform_variables(VARIABLES_TF)}
    secret = variables["client_secret"]
    assert secret.sensitive and secret.default == "null" and not secret.required
    assert secret.description == 'Not used by CI (OIDC); "quoted" text.'
    assert variables["one_line"].type == "number" and variables["one_line"].required


def test_every_variable_of_every_layer_is_read(ref):
    for path in sorted((REPO_ROOT / "infra" / "layers").glob("*/variables.tf")):
        text = path.read_text(encoding="utf-8")
        declared = [line.split('"')[1] for line in text.splitlines() if line.startswith("variable ")]
        variables = ref.terraform_variables(text)
        assert [v.name for v in variables] == declared, path
        assert all(v.type for v in variables), path
        assert all(v.description for v in variables), f"{path}: every variable is described"


@pytest.mark.parametrize(
    "text, expected",
    [
        ("string", "string"),
        (
            "map(object({ a = string b = optional(number) c = optional(bool, true) d = list(string) }))",
            "map(object({…}))",
        ),
        ('{ sales = { sources = ["crm", "erp"], engineers_group = "grp-sales-engineers" } }', "{…}"),
        ('["one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"]', "[…]"),
    ],
)
def test_long_types_and_defaults_are_shortened_to_their_shape(ref, text, expected):
    assert ref.shorten(text) == expected


# --- Markdown cells ------------------------------------------------------------------------------


def test_cells_escape_markdown_outside_code(ref):
    text = "Catalog <env>_<domain>, `<<FILL_ME>>` and `a|b`, resources/*.yml | [x]"
    assert ref.cell(text) == r"Catalog &lt;env&gt;\_&lt;domain&gt;, `<<FILL_ME>>` and `a|b`, resources/\*.yml \| \[x\]"


def test_underscores_outside_code_are_not_emphasis(ref):
    # Between two non-word characters (`&gt;_&lt;`) a pair of underscores would render as italics.
    assert ref.cell("<env>_platform holds bronze_<source>, `a_b` stays") == (
        r"&lt;env&gt;\_platform holds bronze\_&lt;source&gt;, `a_b` stays"
    )


@pytest.mark.parametrize(
    ("spec", "shown"),
    [
        ({"default": 1000}, "`1000`"),
        ({"default": True}, "`true`"),
        ({"default": 0.5}, "`0.5`"),
        ({"default": ["a", 1]}, "`[a, 1]`"),
    ],
)
def test_bundle_defaults_are_shown_as_written(ref, spec, shown):
    # yaml.safe_dump ends a plain scalar with the document end marker "...", not part of the value.
    assert ref._bundle_value(spec) == shown


def test_placeholders_are_shown_as_code(ref):
    assert ref.cell("Account ID. <<FILL_ME>>") == "Account ID. `<<FILL_ME>>`"


def test_empty_values_are_shown_as_an_empty_string(ref):
    assert ref.code("") == '`""`'
    assert ref.code("`x`") == "`` `x` ``"


def test_layers_list_the_variable_files_they_are_applied_with(ref, tmp_path):
    for name in (
        "dev/common.tfvars",
        "dev/30-databricks-workspace.tfvars",
        "dev/backend.hcl",
        "_global/15-account-global.tfvars",
        "_global/bootstrap.tfvars.example",
        "_global/bootstrap.backend.hcl",
    ):
        (tmp_path / "infra" / "envs" / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "infra" / "envs" / name).write_bytes(b"")
    layers = tmp_path / "infra" / "layers"
    assert ref._value_files(tmp_path, layers / "30-databricks-workspace") == [
        "infra/envs/dev/common.tfvars",
        "infra/envs/dev/30-databricks-workspace.tfvars",
    ]
    assert ref._value_files(tmp_path, layers / "15-account-global") == ["infra/envs/_global/15-account-global.tfvars"]
    assert ref._value_files(tmp_path, layers / "00-bootstrap") == ["infra/envs/_global/bootstrap.tfvars.example"]


# --- JSON schemas --------------------------------------------------------------------------------

SCHEMA = {
    "type": "object",
    "required": ["wave", "tables"],
    "$defs": {"name": {"type": "string", "description": "snake_case name"}},
    "properties": {
        "wave": {"$ref": "#/$defs/name", "description": "Name of the wave."},
        "mode": {"enum": ["full", "incremental"]},
        "options": {"type": "object", "additionalProperties": {"type": "string"}, "description": "Reader options."},
        "tables": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["name"],
                "properties": {
                    "name": {"$ref": "#/$defs/name"},
                    "keys": {"type": "array", "items": {"type": "string"}},
                },
                "allOf": [{"if": {"required": ["checks"]}, "then": {"required": ["keys"]}}],
            },
        },
    },
}


def test_schema_fields_are_listed_to_the_leaves_with_references_resolved(ref):
    fields = {f.path: f for f in ref.schema_fields(SCHEMA)}
    assert list(fields) == ["wave", "mode", "options", "tables", "tables[].name", "tables[].keys"]
    assert (fields["wave"].type, fields["wave"].required, fields["wave"].description) == (
        "string",
        True,
        "Name of the wave.",
    )
    assert fields["mode"].type == "one of `full`, `incremental`"
    assert fields["options"].type == "map of string"
    assert fields["tables"].type == "array of object" and fields["tables"].required
    assert (fields["tables[].name"].required, fields["tables[].name"].description) == (True, "snake_case name")
    assert fields["tables[].keys"].type == "array of string" and not fields["tables[].keys"].required


def test_schema_conditional_rules_are_listed_with_their_place(ref):
    assert ref.schema_rules(SCHEMA) == [
        ("tables[]", '{"if": {"required": ["checks"]}, "then": {"required": ["keys"]}}')
    ]


# --- key=value settings --------------------------------------------------------------------------


def test_settings_take_the_comment_right_above_them(ref):
    text = "# File header.\n\n# The CLI.\nCLI=1.30\nUV=0.11\n# Two\n# lines.\nJAVA=21\n"
    assert ref.key_values(text, separator="=") == [
        ("CLI", "1.30", "The CLI."),
        ("UV", "0.11", ""),
        ("JAVA", "21", "Two lines."),
    ]


def test_azure_devops_settings_are_read_with_their_comments(ref):
    text = "# Header.\nvariables:\n  # Pool of the dev\n  # identities.\n  DEV_POOL: <<FILL_ME>>\n  OTHER: x\n"
    assert ref.key_values(text, separator=":") == [
        ("DEV_POOL", "<<FILL_ME>>", "Pool of the dev identities."),
        ("OTHER", "x", ""),
    ]


def test_every_github_variable_of_the_workflows_is_described(ref):
    used = ref.github_variables(REPO_ROOT)
    if not used:
        pytest.skip("GitHub Actions option removed")
    assert set(used) == set(ref.GITHUB_VARIABLES)


# --- the page ------------------------------------------------------------------------------------


def test_the_page_is_stable(ref):
    assert ref.render(REPO_ROOT) == ref.render(REPO_ROOT)


def test_the_committed_page_is_current(ref):
    assert ref.main(["--check"]) == 0, "run: uv run --frozen python ci/scripts/config_reference.py --write"


def _small_repository(tmp_path: Path) -> Path:
    layer = tmp_path / "infra" / "layers" / "10-azure-foundation"
    layer.mkdir(parents=True)
    (layer / "variables.tf").write_bytes(
        b'variable "location" {\n  description = "Azure region."\n  type = string\n}\n'
    )
    return tmp_path


def test_write_then_check_passes_and_a_new_variable_makes_check_fail_with_a_diff(ref, tmp_path, capsys):
    repo = _small_repository(tmp_path)
    assert ref.main(["--write"], repo=repo) == 0
    page = repo / "docs" / "reference" / "configuration.md"
    assert "`location`" in page.read_text(encoding="utf-8")
    assert ref.main(["--check"], repo=repo) == 0

    variables = repo / "infra" / "layers" / "10-azure-foundation" / "variables.tf"
    variables.write_bytes(
        variables.read_bytes() + b'\nvariable "zone" {\n  description = "Zone."\n  type = string\n}\n'
    )
    capsys.readouterr()
    assert ref.main(["--check"], repo=repo) == 1
    output = capsys.readouterr()
    assert "+| `zone` |" in output.out
    assert "--write" in output.err


def test_sections_whose_files_are_missing_are_left_out(ref, tmp_path):
    page = ref.render(_small_repository(tmp_path))
    assert "## Terraform layer variables" in page
    assert "## Bundle variables" not in page and "## GitHub Actions variables" not in page


def test_usage_errors_exit_2(ref, capsys):
    with pytest.raises(SystemExit) as exit_info:
        ref.main([])
    assert exit_info.value.code == 2


def test_placeholders_are_counted_where_values_are_filled_in(ref, tmp_path):
    repo = _small_repository(tmp_path)
    (repo / "infra" / "envs" / "dev").mkdir(parents=True)
    (repo / "infra" / "envs" / "dev" / "common.tfvars").write_bytes(b'a = "<<FILL_ME>>"\nb = "<<FILL_ME>>"\n')
    (repo / "docs").mkdir()
    (repo / "docs" / "guide.md").write_bytes(b"Replace every <<FILL_ME>>.\n")
    (repo / "README.md").write_bytes(b"Values marked <<FILL_ME>> are yours.\n")
    (repo / "CONTRIBUTING.md").write_bytes(b"Never commit real values: keep <<FILL_ME>>.\n")
    (repo / ".github").mkdir()
    (repo / ".github" / "pull_request_template.md").write_bytes(b"- [ ] `<<FILL_ME>>` placeholders only\n")
    assert ref.fill_me(repo) == {"infra/envs/dev/common.tfvars": 2}


def test_the_repository_page_is_in_place():
    assert PAGE.is_file()
