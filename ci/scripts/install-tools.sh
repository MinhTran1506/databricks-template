#!/usr/bin/env bash
# Install CI tools at the versions of ci/versions.env, each archive checked against the SHA-256
# committed in ci/tool-checksums.txt.
#
#   ci/scripts/install-tools.sh <tool>...           # uv, databricks, terraform, tflint
#   ci/scripts/install-tools.sh --update-checksums  # after a version change: rewrite the checksums file
#   ci/scripts/install-tools.sh --check-checksums   # offline: every tool and platform has a checksum
#
# Used where no pinned setup action installs the tool: GitHub Actions (Databricks CLI, Terraform,
# tflint), Azure Pipelines (all four) and the devcontainer. The binaries go to $TOOLS_DIR (default
# .cache/tools, gitignored); later steps get that folder on their PATH (Azure Pipelines:
# task.prependpath; GitHub Actions: $GITHUB_PATH). Release platforms: linux or darwin, amd64 or
# arm64 ($TOOLS_PLATFORM, default from uname). Needs curl, tar and python3.
#
# Why committed checksums: the sums a release publishes come from the same place as its archive, so
# checking against them at install time only catches a corrupted download. The committed values
# are taken once, when the version changes (--update-checksums, reviewed like code); an archive
# replaced on the release afterwards no longer matches and is not installed. The Databricks
# setup-cli action and its install.sh are not used: they check no checksum (and install.sh writes
# to /usr/local/bin with sudo).
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

TOOLS="uv, databricks, terraform, tflint"
USAGE="install-tools.sh <tool>... ($TOOLS) | --update-checksums | --check-checksums"
ALL_TOOLS=(uv databricks terraform tflint)
PLATFORMS=(linux_amd64 linux_arm64 darwin_amd64 darwin_arm64)
TOOL_CHECKSUMS="${TOOL_CHECKSUMS:-$REPO_ROOT/ci/tool-checksums.txt}"

mode=install
case "${1:-}" in
"") usage "$USAGE" ;;
--update-checksums | --check-checksums)
  [[ $# -eq 1 ]] || usage "$USAGE"
  mode="${1#--}"
  ;;
*)
  for tool in "$@"; do
    case "$tool" in
    uv | databricks | terraform | tflint) ;;
    *) usage "unknown tool '$tool' ($TOOLS)" ;;
    esac
  done
  ;;
esac
load_versions

# release <tool> <platform>: sets SUMS_URL (the sums the release publishes), ARCHIVE_URL and FILES
# (the binaries inside the archive).
release() {
  local tool="$1" platform="$2" os="${2%_*}" arch="${2#*_}" base triple
  case "$tool" in
  uv)
    # uv names its builds by target triple; the archive holds uv-<triple>/uv and uvx.
    case "$platform" in
    linux_amd64) triple=x86_64-unknown-linux-gnu ;;
    linux_arm64) triple=aarch64-unknown-linux-gnu ;;
    darwin_amd64) triple=x86_64-apple-darwin ;;
    darwin_arm64) triple=aarch64-apple-darwin ;;
    esac
    base="https://github.com/astral-sh/uv/releases/download/$UV_VERSION"
    SUMS_URL="$base/uv-$triple.tar.gz.sha256"
    ARCHIVE_URL="$base/uv-$triple.tar.gz"
    FILES=("uv-$triple/uv" "uv-$triple/uvx")
    ;;
  databricks)
    base="https://github.com/databricks/cli/releases/download/v$DATABRICKS_CLI_VERSION"
    SUMS_URL="$base/databricks_cli_${DATABRICKS_CLI_VERSION}_SHA256SUMS"
    ARCHIVE_URL="$base/databricks_cli_${DATABRICKS_CLI_VERSION}_${os}_${arch}.zip"
    FILES=(databricks)
    ;;
  terraform)
    base="https://releases.hashicorp.com/terraform/$TERRAFORM_VERSION"
    SUMS_URL="$base/terraform_${TERRAFORM_VERSION}_SHA256SUMS"
    ARCHIVE_URL="$base/terraform_${TERRAFORM_VERSION}_${os}_${arch}.zip"
    FILES=(terraform)
    ;;
  tflint)
    base="https://github.com/terraform-linters/tflint/releases/download/v$TFLINT_VERSION"
    SUMS_URL="$base/checksums.txt"
    ARCHIVE_URL="$base/tflint_${os}_${arch}.zip"
    FILES=(tflint)
    ;;
  esac
}

# pinned <archive URL>: its committed SHA-256 (empty when the file has none).
pinned() {
  [[ -f "$TOOL_CHECKSUMS" ]] || return 0
  awk -v url="$1" '$1 !~ /^#/ && $2 == url { print $1 }' "$TOOL_CHECKSUMS"
}

sha256() {
  "$PYTHON" -c 'import hashlib, sys; print(hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest())' "$1"
}

# --update-checksums: the sums each release publishes, for every tool and platform, into a new file
# that replaces ci/tool-checksums.txt only when every release listed its archive.
update_checksums() {
  local tool platform name sums expected out
  local -A fetched=()
  out="$CI_TMP/tool-checksums.txt"
  {
    printf '# SHA-256 of each release install-tools.sh installs, per platform, at the versions of\n'
    printf '# ci/versions.env. Written by ci/scripts/install-tools.sh --update-checksums after a version\n'
    printf '# change, from the sums each release publishes: review the diff like code.\n'
  } >"$out"
  for tool in "${ALL_TOOLS[@]}"; do
    for platform in "${PLATFORMS[@]}"; do
      release "$tool" "$platform"
      if [[ -z "${fetched[$SUMS_URL]:-}" ]]; then
        fetched[$SUMS_URL]="$CI_TMP/sums.${#fetched[@]}"
        run curl -fsSL --retry 3 -o "${fetched[$SUMS_URL]}" "$SUMS_URL"
      fi
      sums="${fetched[$SUMS_URL]}"
      name="${ARCHIVE_URL##*/}"
      # Sums files list "<sha256>  <file>" (or "<sha256> *<file>").
      expected="$(awk -v name="$name" '$2 == name || $2 == "*" name { print $1 }' "$sums")"
      [[ "$expected" =~ ^[0-9a-f]{64}$ ]] || die "$tool: $SUMS_URL lists no SHA-256 for $name"
      printf '%s  %s\n' "$expected" "$ARCHIVE_URL" >>"$out"
    done
  done
  cp "$out" "$TOOL_CHECKSUMS"
  log "wrote $TOOL_CHECKSUMS"
}

# --check-checksums: every tool and platform at the current versions has a committed checksum.
check_checksums() {
  local tool platform missing=() count=0
  for tool in "${ALL_TOOLS[@]}"; do
    for platform in "${PLATFORMS[@]}"; do
      release "$tool" "$platform"
      if [[ -n "$(pinned "$ARCHIVE_URL")" ]]; then
        count=$((count + 1))
      else
        missing+=("$ARCHIVE_URL")
      fi
    done
  done
  ((${#missing[@]} == 0)) ||
    die "no pinned checksum in $TOOL_CHECKSUMS for: ${missing[*]} (run ci/scripts/install-tools.sh --update-checksums)"
  log "checksums pinned for $count releases"
}

# install_release <tool>: download $ARCHIVE_URL, compare with its committed checksum, copy $FILES.
install_release() {
  local tool="$1" work name expected actual file
  name="${ARCHIVE_URL##*/}"
  expected="$(pinned "$ARCHIVE_URL")"
  [[ -n "$expected" ]] ||
    die "no pinned checksum for $ARCHIVE_URL in $TOOL_CHECKSUMS: run ci/scripts/install-tools.sh --update-checksums"
  work="$(mktemp -d "$CI_TMP/$tool.XXXXXX")"
  run curl -fsSL --retry 3 -o "$work/$name" "$ARCHIVE_URL"
  actual="$(sha256 "$work/$name")"
  [[ "$expected" == "$actual" ]] ||
    die "checksum of $name is $actual, ci/tool-checksums.txt pins $expected: not installed"
  mkdir "$work/files"
  case "$name" in
  *.zip) "$PYTHON" -m zipfile -e "$work/$name" "$work/files" ;;
  *.tar.gz) tar -xzf "$work/$name" -C "$work/files" ;;
  esac
  for file in "${FILES[@]}"; do
    cp "$work/files/$file" "$TOOLS_DIR/${file##*/}"
    chmod 0755 "$TOOLS_DIR/${file##*/}"
  done
  log "installed $tool into $TOOLS_DIR"
}

detect_platform() {
  local os arch
  case "$(uname -s)" in
  Linux) os=linux ;;
  Darwin) os=darwin ;;
  *) os="$(uname -s)" ;;
  esac
  case "$(uname -m)" in
  x86_64 | amd64) arch=amd64 ;;
  aarch64 | arm64) arch=arm64 ;;
  *) arch="$(uname -m)" ;;
  esac
  printf '%s_%s\n' "$os" "$arch"
}

case "$mode" in
update-checksums)
  update_checksums
  exit 0
  ;;
check-checksums)
  check_checksums
  exit 0
  ;;
esac

TOOLS_PLATFORM="${TOOLS_PLATFORM:-$(detect_platform)}"
case "$TOOLS_PLATFORM" in
linux_amd64 | linux_arm64 | darwin_amd64 | darwin_arm64) ;;
*) die "no release for platform $TOOLS_PLATFORM (linux or darwin, amd64 or arm64)" ;;
esac

TOOLS_DIR="${TOOLS_DIR:-$REPO_ROOT/.cache/tools}"
if [[ "$TOOLS_DIR" != /* && ! "$TOOLS_DIR" =~ ^[A-Za-z]: ]]; then
  TOOLS_DIR="$REPO_ROOT/$TOOLS_DIR" # later steps run in other directories
fi
mkdir -p "$TOOLS_DIR"

for tool in "$@"; do
  release "$tool" "$TOOLS_PLATFORM"
  install_release "$tool"
done

if [[ -n "${TF_BUILD:-}" ]]; then
  printf '##vso[task.prependpath]%s\n' "$TOOLS_DIR"
fi
if [[ -n "${GITHUB_PATH:-}" ]]; then
  printf '%s\n' "$TOOLS_DIR" >>"$GITHUB_PATH"
fi
