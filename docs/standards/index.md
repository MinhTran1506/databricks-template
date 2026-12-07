# Standards

The rules every change to this repository follows, whoever makes it. Most of them are checked by a
machine before a reviewer looks: the linters, the test suites, the bundle conformance check and the
strict documentation build all run on every pull request. The rest is what reviewers look for, and
is written down here so that a review is a check against a list, not a matter of taste.

| Page | Covers | Checked by |
|---|---|---|
| [Coding](coding.md) | Python, SQL, YAML, Terraform and shell style; pure transformations and configuration; the test levels; file names | `uv run just lint`, `uv run just test`, `bash ci/scripts/tf-check.sh` |
| [Data quality](data-quality.md) | expectations and their actions, rule sets, quarantine tables, the data quality results, rule set tests | the contract and data quality tests, the dashboard |
| [Documentation](documentation.md) | where pages live, links, status flags, the generated configuration reference, the site build, diagrams | `uv run just docs`, the docs contract tests |
| [Pull requests](pull-requests.md) | templates, code owners, required checks, what reviewers check per kind of change, commit messages | branch protection or branch policies |
| [Production readiness](production-readiness.md) | the checklist a data product passes before its first prod deployment | the product team and its reviewers |

## Where the rules are enforced

| Rule | Enforced by | When |
|---|---|---|
| lint and format | [lint.sh](../../ci/scripts/lint.sh), the git hooks of [.pre-commit-config.yaml](../../.pre-commit-config.yaml) | every commit (hooks), every pull request |
| unit, contract and data quality tests | [test.sh](../../ci/scripts/test.sh) `unit` | every pull request |
| bundle structure: run identity, mandatory tags, serverless or a reason, published event logs, no Terraform-owned resources | [check_bundle_conformance.py](../../ci/scripts/check_bundle_conformance.py) after `databricks bundle validate --strict` | every pull request, every deployment |
| Terraform format, validation, tests, tflint, checkov | [tf-check.sh](../../ci/scripts/tf-check.sh) | every pull request touching `infra/` |
| documentation links, anchors and nav | [docs.sh](../../ci/scripts/docs.sh) | every pull request |
| review by the owners of the changed paths | [CODEOWNERS](../../.github/CODEOWNERS) or required reviewers per path | every pull request |

A rule that only a reviewer can check is a candidate for a check: propose one in a pull request
when the same comment comes up twice.

Related: [naming](../governance/naming.md) (names of Azure, Unity Catalog, bundle and CI objects),
[tagging and classification](../governance/tagging-classification.md), the
[CI/CD guide](../../ci/README.md).
