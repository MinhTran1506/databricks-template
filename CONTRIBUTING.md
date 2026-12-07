# Contributing

Every change reaches `main` through a pull request, and every merge to `main` is deployed to test
and, after an approval, to prod. The pull request is the last point where a person reads the change
before it runs against shared data, so keep it small and say how you checked it.

## The loop

1. **Branch** from an up-to-date `main`; keep the branch short-lived.
2. **Set up once:** `uv sync --frozen`, then `uv run --frozen pre-commit install` (or `uv run just
   setup`). Python 3.12 and Java 17 or 21 are needed for the local Spark tests.
3. **Change, then check locally** with the commands CI runs:

    ```bash
    bash ci/scripts/lint.sh           # every linter, including the generated configuration reference
    bash ci/scripts/test.sh unit      # unit, contract and data-quality tests, then each product's tests
    bash ci/scripts/test.sh bundles   # offline `bundle validate --strict` of every bundle and target
    bash ci/scripts/docs.sh           # the documentation site, strictly
    ```

    A bundle change is also deployed to your own dev target: `uv run just deploy
    bundles/<domain>/<product> <your-profile>`. Choose the profile yourself; nothing here picks one.
4. **Open the pull request** with the template: what and why, how it was checked, the checklist.
   Commit messages follow `type(scope): summary` (Conventional Commits).
5. **Review:** the code owners of the paths you changed approve ([.github/CODEOWNERS](.github/CODEOWNERS);
   on Azure DevOps the required-reviewer policy per path). Merge when the checks are green.

## Where the rules are

The standards pages are the reference for review: [coding](docs/standards/coding.md),
[data quality](docs/standards/data-quality.md), [documentation](docs/standards/documentation.md),
[pull requests](docs/standards/pull-requests.md) and the
[production readiness checklist](docs/standards/production-readiness.md). The how-to guides under
[docs/how-to/](docs/how-to/index.md) cover the common changes (a table, a source, a domain, an
environment).

## Never commit

- Secrets, tokens, connection strings or keys. Secrets live in Key Vault and the workspace secret
  scope; code reads them by name.
- Real company values. Names, workspace URLs, subscription, tenant and application IDs, group
  names, addresses and cost centers stay `<<FILL_ME>>` placeholders in this template.
- Generated or local files: `.cache/`, `spark-warehouse/`, `derby.log`, `.terraform/`, `*.tfstate`.

## License

The template ships without a `LICENSE` file: the company that adopts it chooses one.
