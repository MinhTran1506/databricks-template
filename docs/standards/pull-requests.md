# Pull requests

Every change reaches `main` through a pull request, and every merge to `main` goes to test, then,
after an approval, to prod. The pull request is therefore the last point where a person reads the
change before it runs against shared data: the checks catch what a machine can, the reviewers the
rest.

```mermaid
flowchart LR
  B["Short-lived branch"] --> PR["Pull request: template, CI checks"]
  PR --> R["Review by code owners"] --> M["Merge to main"]
  M --> T["CD: test and integration suite"] --> A["Prod approval"] --> P["Prod"]
  M --> TF["Terraform: dev, then test and prod after approvals"]
```

## The template

GitHub and Azure DevOps fill the description from
[.github/pull_request_template.md](../../.github/pull_request_template.md) or
[.azuredevops/pull_request_template.md](../../.azuredevops/pull_request_template.md):

| Section | Write |
|---|---|
| What and why | the change in a few lines, and its reason (ticket, work item, incident, request) |
| How it was checked | `bash ci/scripts/lint.sh`, `bash ci/scripts/test.sh unit` (and `bundles` or `delta` when bundles or MERGE logic changed), a deployment to your dev target with the changed jobs or pipelines run |
| Checklist | a new product registered in `ci/bundle-paths.yml` and in the code owners; removed or renamed pipelines, tables or volumes listed (CD refuses destructive deployments); the Terraform plan matches the intent; no secrets, URLs, IDs or company names; preview features flagged; documentation updated |

Leave no box silently unchecked: either check it or say why it does not apply.

## Code owners and reviewers

On GitHub, [.github/CODEOWNERS](../../.github/CODEOWNERS) assigns the reviewers, and branch
protection requires a code owner's approval. The last matching line wins:

| Path | Owners | Why |
|---|---|---|
| everything else (`*`) | the data platform team | the default |
| `/.github/`, `/.azuredevops/`, `/ci/`, `/infra/` | platform admins | a change here can act as a deploy or Terraform identity |
| `/bundles/_shared/` | platform admins | settings every bundle includes |
| `/src/dataplatform/` | the data platform team | the library every bundle installs |
| `/bundles/<domain>/<product>/` | the product's team | one line per product, from its `CODEOWNERS.snippet` |

The team names are `<<FILL_ME>>` until set. On Azure DevOps the same split is the branch policy's
required reviewers per path (`.azuredevops/`, `ci/`, `infra/`, `bundles/_shared/`,
`src/dataplatform/` and each product folder).

## Branch protection and required checks

The settings are in the [CI/CD guide](../../ci/README.md) (GitHub "Repository settings", Azure
DevOps "Project settings"); the workflows rely on them and cannot enforce them.

| | GitHub (branch protection of `main`) | Azure DevOps (branch policy of `main`) |
|---|---|---|
| Review | code owners' approval; stale approvals dismissed on a new push; the most recent push approved by someone else | required reviewers per path; votes reset on a new push; the last pusher cannot approve |
| Required checks | the `ci` workflow (changes, lint, tests, delta, bundles, terraform-checks) and the `docs` build | build validation with the `ci` pipeline (which includes the docs build) and the `terraform` pipeline |
| Terraform plan | the `terraform` workflow plans the changed dev layers and comments the plan on the pull request | the `terraform` pipeline's run summary (Extensions tab) shows the plan |
| Bypass | nobody, no force pushes | nobody holds the bypass permissions |

Test and prod Terraform changes are planned only after the merge, on `main`, before their
approval: describe them in the pull request, the reviewers of the approval read the plan then.

## What reviewers check

The checks prove the change is well-formed; reviewers judge whether it is right. Per kind of
change:

| Change | Check |
|---|---|
| Bundle resources (`bundles/`) | the job or pipeline is serverless, or carries `classic_compute_reason`; tags, run identity and permissions come from the shared files, not overridden; notifications go to distribution lists; `performance_target` and `budget_policy_id` as the [cost controls](../operations/cost-controls.md) describe; removed or renamed resources are listed; a new product is in `ci/bundle-paths.yml` and the code owners |
| Pipeline and job code (`src/`, a product's `src/`) | logic in pure functions with unit tests; no literals; expectations on streaming tables; a rule change has its data quality case and, for `fail` and `drop`, the data owner's agreement; a change of keys, `sequence_by` or SCD type says which tables need a [full refresh](../operations/runbooks.md#pipeline-full-refresh) and when |
| Shared library (`src/dataplatform`) | backward compatibility, or every caller updated in the same pull request; no new runtime dependency without a reason |
| Terraform (`infra/`) | the plan matches the intent; nothing destroys or replaces a data store; new variables typed, described and validated; checkov skips inline with a reason; the configuration reference regenerated; no secret values in `*.tfvars` |
| CI (`.github/`, `.azuredevops/`, `ci/`) | actions pinned to a full commit SHA listed in `ALLOWED_ACTIONS`; a tool version change comes with its checksums (`install-tools.sh --update-checksums`); identities keep least privilege; both options changed alike, or the unused one deleted; a change to a global path redeploys every bundle |
| Documentation | the pages of the changed folders updated; flags in the register; the site builds ([documentation standard](documentation.md)) |

A first prod deployment of a data product also goes through the
[production readiness checklist](production-readiness.md).

## Commit messages

The history uses the Conventional Commits form, `type(scope): summary`:

| Type | For | Example from the history |
|---|---|---|
| `feat` | a new capability | `feat(migration): per-wave Synapse reconciliation job and bundle` |
| `fix` | a bug fix | `fix(infra): grants needed by bundle-deployed gateways and dev jobs` |
| `docs` | documentation only | `docs(migration): migration guides, cutover checklist and runbook` |
| `test` | tests only | `test: Delta and stream tests, integration suite, reset and SQL example jobs` |
| `ci` | pipelines and CI scripts | `ci: GitHub Actions and Azure DevOps pipelines` |
| `chore` | tooling, dependencies | `chore: uv workspace, sqlfluff and shared test fixtures; infra foreign catalogs` |

The scope is the area (`infra`, `bundles`, `dataplatform`, `template`, `ci`, `migration`,
`observability`, a product). The summary says what changed; the body says why, when that is not
obvious. No check enforces the form.

## Small pull requests

- **One concern per pull request.** A reviewer reads 200 lines carefully and skims 2,000; a revert
  of a small change takes back only what broke.
- **Infrastructure before the code that needs it.** After a merge, the Terraform pipeline and CD
  run independently. A product that needs a new domain, schema, grant or connection merges the
  Terraform change first and waits for its apply in test and prod, then merges the bundle.
- **Destructive changes on their own.** A pull request that removes or renames pipelines, tables or
  volumes says so, so that whoever re-runs CD with `allow_destructive` (`allowDestructive` on Azure
  DevOps) knows what the flag approves ([destructive deployments](../../ci/README.md#destructive-deployments)).
- **Short-lived branches** from `main`, rebased or merged with `main` while open; a hotfix is a
  branch and a pull request like any other ([branching](../../ci/README.md#branching)).
