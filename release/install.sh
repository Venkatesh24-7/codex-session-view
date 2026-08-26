#!/usr/bin/env bash
set -euo pipefail

version="${CODEX_SESSION_VIEW_VERSION:-1.0.5}"
base_url="${CODEX_SESSION_VIEW_BASE_URL:-https://github.com/Venkatesh24-7/codex-session-view/releases/download/v${version}}"
artifact="codex-session-view-${version}.tar.gz"

if [[ "$base_url" != https://* ]]; then
  printf '%s\n' "Release URL must use HTTPS." >&2
  exit 2
fi

case "$(uname -s)" in
  Darwin|Linux) ;;
  *) printf '%s\n' "Unsupported platform: $(uname -s)" >&2; exit 2 ;;
esac

case "$(uname -m)" in
  arm64|aarch64|x86_64|amd64) ;;
  *) printf '%s\n' "Unsupported architecture: $(uname -m)" >&2; exit 2 ;;
esac

temp_root="${TMPDIR:-/tmp}"
stage="$(mktemp -d "$temp_root/codex-session-view.XXXXXX")"
cleanup() {
  if [[ -n "$stage" && -d "$stage" && "$stage" == "$temp_root"/codex-session-view.* ]]; then
    rm -rf -- "$stage"
  fi
}
trap cleanup EXIT INT TERM

curl -fsSL "$base_url/$artifact" -o "$stage/$artifact"
curl -fsSL "$base_url/SHA256SUMS" -o "$stage/SHA256SUMS"

expected="$(awk -v name="$artifact" '$2 == name {print $1}' "$stage/SHA256SUMS")"
if [[ ! "$expected" =~ ^[0-9a-fA-F]{64}$ ]]; then
  printf '%s\n' "Missing valid checksum for $artifact" >&2
  exit 2
fi
actual="$(shasum -a 256 "$stage/$artifact" | awk '{print $1}')"
if [[ "$actual" != "$expected" ]]; then
  printf '%s\n' "Checksum verification failed for $artifact" >&2
  exit 2
fi

tar -xzf "$stage/$artifact" -C "$stage"
release_root="$stage/codex-session-view-$version"
if [[ ! -x "$release_root/scripts/install-local.sh" ]]; then
  printf '%s\n' "Release artifact is incomplete" >&2
  exit 2
fi

"$release_root/scripts/install-local.sh"
"$HOME/.local/bin/codex-session-view" status
"$HOME/.local/bin/codex-session-view" doctor || true
