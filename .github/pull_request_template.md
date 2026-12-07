## What and why

<!-- The change in a few lines, and the reason for it (ticket, incident, request). -->

## How it was checked

- [ ] `bash ci/scripts/lint.sh`
- [ ] `bash ci/scripts/test.sh unit` (and `bundles` / `delta` when bundles or MERGE logic changed)
- [ ] Deployed to my dev target (`databricks bundle deploy -t dev --profile <my profile>`) and ran the changed jobs or pipelines

## Checklist

- [ ] A new data product pasted its `ci-paths.snippet` into `ci/bundle-paths.yml` and its line into `.github/CODEOWNERS`
- [ ] Removed or renamed pipelines, tables or volumes are listed here: CD refuses destructive deployments until someone re-runs it with `allow_destructive`
- [ ] Terraform: the dev plan comment matches the intent; changes to test or prod only are described here (they are planned on main, before their approval)
- [ ] No secrets, tokens, workspace URLs, IDs or company names (`<<FILL_ME>>` placeholders only)
- [ ] Preview features are marked `[PREVIEW]` / `[BETA]` where they are used
- [ ] Documentation updated (README of the changed folder, `docs/`)
