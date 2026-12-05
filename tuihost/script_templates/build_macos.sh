#!/usr/bin/env bash
# TEMPLATE: build a TUI application as a macOS app with TUI Host.
#
# Copy this script into the repository of the TUI application (the "build
# application") and edit the "Application" block below. Run it there, on a Mac:
#
#   ./build_macos.sh                           # online: tuihost from PyPI
#   WHEELHOUSE=~/wheelhouse ./build_macos.sh   # offline: everything from a wheelhouse
#
# The application's GUI entry script (ENTRY) is the one calling
# tuihost.bundle.run(); see the TUI Host README.
#
# Settings (environment variables):
#   PYTHON=python3.13       interpreter for the build venv (default python3); use a
#                           python.org build: a Homebrew Python targets the host macOS
#   MACOS_MIN=15.0          oldest macOS the app runs on (checked after the build)
#   GHOSTTY_ZIP=<zip>       libghostty-vt release zip (default: from WHEELHOUSE, else download)
#   TUIHOST_VERSION=<spec>  tuihost requirement, e.g. "tuihost==0.2.0" (default: latest)
#
# Signing (default: ad hoc, the app runs on this Mac only):
#   SIGN_IDENTITY="Developer ID Application: Name (TEAMID)"   sign for distribution
#   NOTARIZE=1              notarize and staple (needs SIGN_IDENTITY and one of:)
#     NOTARY_PROFILE=<name>                     keychain profile made once with
#                                               xcrun notarytool store-credentials
#     NOTARY_APPLE_ID=<id> NOTARY_TEAM_ID=<id> NOTARY_PASSWORD=<app-specific password>
#   ENTITLEMENTS=<plist>    entitlements (default: those of tuihost.build)
#
# A wheelhouse is made, on a machine with internet and the same macOS/Python, with:
#   python -m tuihost.wheelhouse ~/wheelhouse --app <this checkout>
#
# Needs Xcode Command Line Tools (clang for Nuitka and the libghostty-vt link).
set -euo pipefail

# ---- Application: edit these ------------------------------------------------
APP_NAME="My TUI"                    # name of the .app and in the menu bar
PACKAGE="my_tui"                     # the application's Python package
ENTRY="my_tui/gui.py"                # GUI entry script (calls tuihost.bundle.run)
APP_VERSION="${APP_VERSION:-1.0}"    # or read it from your VERSION file
BUNDLE_ID="${BUNDLE_ID:-com.example.my-tui}"
ICON="assets/my-tui.icns"            # optional: skipped when the file is missing
OUTPUT_DIR="dist-macos"
# -----------------------------------------------------------------------------

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_DIR="$SCRIPT_DIR/.venv-macos"
PY="$VENV_DIR/bin/python"
MACOS_MIN="${MACOS_MIN:-15.0}"
TUIHOST_REQ="${TUIHOST_VERSION:-tuihost}"

[ -x "$PY" ] || "${PYTHON:-python3}" -m venv "$VENV_DIR"
# --prefer-binary: never compile a dependency here when a release has a wheel (a
# compiled cryptography links Homebrew OpenSSL and the app breaks on other Macs).
pip_install() { "$PY" -m pip install --quiet --prefer-binary "$@"; }

if [ -n "${WHEELHOUSE:-}" ]; then
    echo "Installing from wheelhouse $WHEELHOUSE (offline)..."
    OFFLINE=(--no-index --find-links "$WHEELHOUSE")
    pip_install "${OFFLINE[@]}" --upgrade pip setuptools wheel
    pip_install "${OFFLINE[@]}" --no-build-isolation -e "$SCRIPT_DIR"
    pip_install "${OFFLINE[@]}" --upgrade "$TUIHOST_REQ[build]"
    if [ -z "${GHOSTTY_ZIP:-}" ]; then
        GHOSTTY_ZIP="$(ls "$WHEELHOUSE"/ghostty/ghostty-vt-*.xcframework.zip 2>/dev/null | tail -1)"
        [ -n "$GHOSTTY_ZIP" ] || { echo "error: no ghostty/*.xcframework.zip in $WHEELHOUSE" >&2; exit 1; }
    fi
else
    echo "Installing dependencies and tuihost..."
    pip_install --upgrade pip
    pip_install -e "$SCRIPT_DIR"
    pip_install --upgrade "$TUIHOST_REQ[build]"
fi

"$PY" -c "import tuihost.build, nuitka" 2>/dev/null || {
    echo "error: tuihost.build or Nuitka missing in $VENV_DIR" >&2
    exit 1
}

if [ -n "${GHOSTTY_ZIP:-}" ]; then
    "$PY" -m tuihost.fetch_libghostty --zip "$GHOSTTY_ZIP"
else
    "$PY" -m tuihost.fetch_libghostty
fi

BUILD_ARGS=()
[ -f "$SCRIPT_DIR/$ICON" ] && BUILD_ARGS+=(--icon "$SCRIPT_DIR/$ICON")
[ -n "${SIGN_IDENTITY:-}" ] && BUILD_ARGS+=(--macos-sign-identity "$SIGN_IDENTITY")
[ -n "${ENTITLEMENTS:-}" ] && BUILD_ARGS+=(--macos-entitlements "$ENTITLEMENTS")
if [ -n "${NOTARIZE:-}" ]; then
    BUILD_ARGS+=(--macos-notarize)
    [ -n "${NOTARY_PROFILE:-}" ] && BUILD_ARGS+=(--macos-keychain-profile "$NOTARY_PROFILE")
    [ -n "${NOTARY_APPLE_ID:-}" ] && BUILD_ARGS+=(--macos-apple-id "$NOTARY_APPLE_ID")
    [ -n "${NOTARY_TEAM_ID:-}" ] && BUILD_ARGS+=(--macos-team-id "$NOTARY_TEAM_ID")
    # tuihost.build reads the app-specific password from this variable.
    [ -n "${NOTARY_PASSWORD:-}" ] && export TUIHOST_NOTARY_PASSWORD="$NOTARY_PASSWORD"
fi

cd "$SCRIPT_DIR"
# Compile the package from this source tree (not via the editable-install hook).
PYTHONPATH="$SCRIPT_DIR" "$PY" -m tuihost.build "$ENTRY" \
    --name "$APP_NAME" \
    --package "$PACKAGE" \
    --version "$APP_VERSION" \
    --bundle-id "$BUNDLE_ID" \
    --macos-min "$MACOS_MIN" \
    --output-dir "$OUTPUT_DIR" \
    ${BUILD_ARGS[@]+"${BUILD_ARGS[@]}"}

echo "Done: $SCRIPT_DIR/$OUTPUT_DIR/$APP_NAME.app"
