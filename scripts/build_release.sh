#!/usr/bin/env bash
set -euo pipefail

# Build a single-file production binary with PyInstaller.
# CRITICAL: Run this on the target Linux machine or in a matching Linux container.
# The binary is platform and architecture specific.
#   - Must run on Linux (not macOS/Windows)
#   - Must match CPU: x86_64 (Intel/AMD) or aarch64 (ARM64)

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUTPUT_NAME="vdcm-logo-scheduler"

cd "$PROJECT_ROOT"

if ! command -v uv >/dev/null 2>&1; then
  echo "ERROR: 'uv' is required but not installed." >&2
  exit 1
fi

if [[ ! -f "main.py" ]]; then
  echo "ERROR: main.py not found in project root: $PROJECT_ROOT" >&2
  exit 1
fi

# Build a deterministic single-file binary.
uv run --with pyinstaller pyinstaller \
  --clean \
  --noconfirm \
  --onefile \
  --name "$OUTPUT_NAME" \
  main.py

echo "Build complete: $PROJECT_ROOT/dist/$OUTPUT_NAME"
