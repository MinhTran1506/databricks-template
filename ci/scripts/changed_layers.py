#!/usr/bin/env python3
"""Which Terraform (layer, environment) pairs a change needs planned and applied, in apply order.

Rules (infra/README.md "Apply the layers"):
- infra/modules/**                         -> every layer of every environment, and the global layer
- infra/layers/<layer>/**                  -> that layer in every environment (15-account-global: _global)
- infra/envs/<env>/<layer>.tfvars          -> that pair
- infra/envs/<env>/{common.tfvars,backend.hcl} -> every layer of that environment
- infra/envs/_global/{15-*.tfvars,backend.hcl} -> the global layer
- layer 00-bootstrap and its _global files -> nothing: a platform admin applies it by hand
- a selected layer of an environment also selects the later layers of that environment: they read
  its outputs (terraform_remote_state; 20 and 30 read 10, 30 reads 20), so a changed Key Vault,
  container or subnet reaches them only when they are planned again (an unchanged plan applies nothing)
Linter settings (.tflint.hcl, .checkov.yaml) are checked by tf-check.sh, not planned.
Renamed files count for their old and their new path (`git diff --no-renames`).

Order: environment by environment (dev, test, prod), layers 10 -> 20 -> 30;
the global layer last, because it runs as the prod Terraform SP (layer 00 `global_state_environment`)
behind the strictest approval.

Usage (from the repository root):
    changed_layers.py --base origin/main | --files changed.txt | --all  [--env dev] [--format json|lines]
    changed_layers.py ... --checks     # true/false: whether the offline checks (tf-check.sh) must run
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections.abc import Iterable, Sequence
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
ENVS_DIR = REPO_ROOT / "infra" / "envs"
GLOBAL = "_global"
ENV_LAYERS = ("10-azure-foundation", "20-databricks-account", "30-databricks-workspace")
GLOBAL_LAYER = "15-account-global"
_KNOWN_ORDER = ("dev", "test", "prod")
# Outside infra/, the files that change what tf-check.sh checks, with which tool versions, or how
# the tools are installed (install-tools.sh on Azure Pipelines).
CHECK_FILES = (
    ".tflint.hcl",
    ".checkov.yaml",
    "ci/scripts/tf-check.sh",
    "ci/scripts/lib.sh",
    "ci/scripts/install-tools.sh",
    "ci/tool-checksums.txt",
    "ci/versions.env",
)


def ordered_envs(names: Iterable[str]) -> list[str]:
    """dev, test, prod first (promotion order), any other name after them; never _global.

    CI never reaches the "any other name" case: `environments()` refuses a folder outside
    `_KNOWN_ORDER` before anything is ordered.
    """
    names = {n for n in names if n != GLOBAL}
    return [n for n in _KNOWN_ORDER if n in names] + sorted(names - set(_KNOWN_ORDER))


def environments(envs_dir: Path = ENVS_DIR) -> list[str]:
    """The environments under infra/envs, in promotion order; an environment CI cannot plan fails.

    The workflows have plan and apply jobs for the environments of _KNOWN_ORDER only: a change under
    another infra/envs/<env>/ would be listed as changed and then planned by no job.
    """
    names = {p.name for p in envs_dir.iterdir() if p.is_dir()} - {GLOBAL}
    unknown = sorted(names - set(_KNOWN_ORDER))
    if unknown:
        raise SystemExit(
            f"error: infra/envs/{', '.join(unknown)}: not a CI environment; add it to _KNOWN_ORDER in "
            "ci/scripts/changed_layers.py and to the workflows (docs/how-to/add-environment.md)"
        )
    return ordered_envs(names)


def _pairs_of(path: str, envs: Sequence[str]) -> set[tuple[str, str]]:
    parts = path.replace("\\", "/").split("/")
    if parts[:2] == ["infra", "modules"]:
        return {(layer, env) for env in envs for layer in ENV_LAYERS} | {(GLOBAL_LAYER, GLOBAL)}
    if parts[:2] == ["infra", "layers"] and len(parts) > 3:
        layer = parts[2]
        if layer == GLOBAL_LAYER:
            return {(GLOBAL_LAYER, GLOBAL)}
        return {(layer, env) for env in envs} if layer in ENV_LAYERS else set()
    if parts[:2] == ["infra", "envs"] and len(parts) == 4:
        env, name = parts[2], parts[3]
        if env == GLOBAL:
            return {(GLOBAL_LAYER, GLOBAL)} if name in (f"{GLOBAL_LAYER}.tfvars", "backend.hcl") else set()
        if env not in envs:
            return set()
        if name in ("common.tfvars", "backend.hcl"):
            return {(layer, env) for layer in ENV_LAYERS}
        layer = name.removesuffix(".tfvars")
        return {(layer, env)} if name.endswith(".tfvars") and layer in ENV_LAYERS else set()
    return set()


def needs_checks(files: Iterable[str]) -> bool:
    """Whether the offline checks (tf-check.sh) must run: anything under infra/ (layer 00 included,
    which is never planned), the linter settings, the check script and the pinned tool versions."""
    paths = [f.strip().replace("\\", "/") for f in files if f.strip()]
    return any(p.startswith("infra/") or p in CHECK_FILES for p in paths)


def _with_later_layers(pairs: set[tuple[str, str]]) -> set[tuple[str, str]]:
    """Each selected environment layer plus the layers after it in that environment (they read its
    outputs). The global layer reads no other layer's state."""
    later = {
        (ENV_LAYERS[i], env)
        for layer, env in pairs
        if layer in ENV_LAYERS
        for i in range(ENV_LAYERS.index(layer), len(ENV_LAYERS))
    }
    return pairs | later


def changed(files: Iterable[str], envs: Sequence[str]) -> list[tuple[str, str]]:
    pairs = _with_later_layers(set().union(*(_pairs_of(f.strip(), envs) for f in files if f.strip())))
    env_rank = {env: i for i, env in enumerate([*envs, GLOBAL])}
    layer_rank = {layer: i for i, layer in enumerate([*ENV_LAYERS, GLOBAL_LAYER])}
    return sorted(pairs, key=lambda p: (env_rank[p[1]], layer_rank[p[0]]))


def git_changed_files(base: str, head: str) -> list[str]:
    # --no-renames: a moved file is listed at its old and its new path (git lists only the new one).
    out = subprocess.run(
        ["git", "diff", "--name-only", "--no-renames", f"{base}...{head}"],
        capture_output=True,
        text=True,
        check=True,
        cwd=REPO_ROOT,
    ).stdout
    return out.splitlines()


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--base", help="Git ref to diff against (merge base with --head)")
    source.add_argument("--files", type=Path, help="file with one changed path per line")
    source.add_argument("--all", action="store_true", help="every layer of every environment")
    parser.add_argument("--head", default="HEAD")
    parser.add_argument(
        "--env",
        help="keep one environment (dev, test, prod or _global); a folder under infra/envs that CI does not know fails every run",
    )
    parser.add_argument("--format", choices=("json", "lines"), default="lines")
    parser.add_argument("--checks", action="store_true", help="print whether tf-check.sh must run (true/false)")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    envs = environments()
    files = ["infra/modules/all"]  # --all: a module change plans everything
    if not args.all:
        files = (
            args.files.read_text(encoding="utf-8").splitlines()
            if args.files
            else git_changed_files(args.base, args.head)
        )
    if args.checks:
        print("true" if needs_checks(files) else "false")
        return 0
    pairs = changed(files, envs)
    if args.env:
        pairs = [p for p in pairs if p[1] == args.env]
    if args.format == "json":
        print(json.dumps([{"layer": layer, "env": env} for layer, env in pairs]))
    elif pairs:
        print("\n".join(f"{layer} {env}" for layer, env in pairs))
    return 0


if __name__ == "__main__":
    sys.exit(main())
