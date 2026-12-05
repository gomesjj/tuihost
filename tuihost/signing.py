"""Code signing for built apps: macOS (Developer ID, notarization) and Windows (Authenticode).

Everything here only *builds command lines* (pure, testable anywhere) and runs
them through :func:`run`; the build (:mod:`tuihost.build`) decides when.

macOS: the default is an ad-hoc signature (``-``): the app runs on the Mac that
built it, and Gatekeeper blocks it elsewhere. With a *Developer ID Application*
identity every Mach-O file is signed inside-out with the hardened runtime and a
secure timestamp, which notarization requires; ``--macos-notarize`` then submits
the app to Apple and staples the ticket.

Windows: unsigned by default (SmartScreen warns). With a certificate (PFX file,
or a certificate in the Windows store / on a hardware token) or custom
``signtool`` arguments, the app's ``.exe`` is signed with ``signtool``.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field

AD_HOC = "-"
DEFAULT_TIMESTAMP_URL = "http://timestamp.digicert.com"

#: Hardened-runtime exceptions a compiled Python app with PyObjC/ctypes needs:
#: libffi closures allocate executable memory.
DEFAULT_ENTITLEMENTS = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>com.apple.security.cs.allow-unsigned-executable-memory</key>
    <true/>
    <key>com.apple.security.cs.disable-library-validation</key>
    <true/>
</dict>
</plist>
"""

#: Environment variables read when the matching option is not given.
ENV_MACOS_IDENTITY = "TUIHOST_MACOS_SIGN_IDENTITY"
ENV_NOTARY_PROFILE = "TUIHOST_NOTARY_PROFILE"
ENV_NOTARY_APPLE_ID = "TUIHOST_NOTARY_APPLE_ID"
ENV_NOTARY_TEAM_ID = "TUIHOST_NOTARY_TEAM_ID"
ENV_NOTARY_PASSWORD = "TUIHOST_NOTARY_PASSWORD"
ENV_WINDOWS_PFX = "TUIHOST_WINDOWS_SIGN_PFX"
ENV_WINDOWS_PFX_PASSWORD = "TUIHOST_WINDOWS_SIGN_PASSWORD"


@dataclass
class SigningConfig:
    macos_identity: str = AD_HOC
    macos_entitlements: str | None = None
    macos_notarize: bool = False
    notary_profile: str | None = None
    notary_apple_id: str | None = None
    notary_team_id: str | None = None
    notary_password: str | None = field(default=None, repr=False)
    windows_pfx: str | None = None
    windows_pfx_password: str | None = field(default=None, repr=False)
    windows_thumbprint: str | None = None
    windows_sign_args: list[str] = field(default_factory=list)
    windows_timestamp_url: str = DEFAULT_TIMESTAMP_URL
    signtool: str = "signtool"

    @property
    def macos_ad_hoc(self) -> bool:
        return self.macos_identity == AD_HOC

    @property
    def windows_enabled(self) -> bool:
        return bool(self.windows_pfx or self.windows_thumbprint or self.windows_sign_args)


def from_args(args) -> SigningConfig:
    """The configuration from parsed build options, environment as fallback."""
    env = os.environ.get
    return SigningConfig(
        macos_identity=args.macos_sign_identity or env(ENV_MACOS_IDENTITY) or AD_HOC,
        macos_entitlements=args.macos_entitlements,
        macos_notarize=args.macos_notarize,
        notary_profile=args.macos_keychain_profile or env(ENV_NOTARY_PROFILE),
        notary_apple_id=args.macos_apple_id or env(ENV_NOTARY_APPLE_ID),
        notary_team_id=args.macos_team_id or env(ENV_NOTARY_TEAM_ID),
        notary_password=env(ENV_NOTARY_PASSWORD),
        windows_pfx=args.windows_sign_pfx or env(ENV_WINDOWS_PFX),
        windows_pfx_password=env(ENV_WINDOWS_PFX_PASSWORD),
        windows_thumbprint=args.windows_sign_thumbprint,
        windows_sign_args=list(args.windows_sign_args or []),
        windows_timestamp_url=args.windows_timestamp_url,
        signtool=args.signtool,
    )


def validate(config: SigningConfig, platform: str) -> list[str]:
    """Problems with the configuration for ``platform``, found before the (long) build."""
    problems = []
    if platform == "macos":
        if config.macos_notarize:
            if config.macos_ad_hoc:
                problems.append("--macos-notarize needs a Developer ID Application identity "
                                "(--macos-sign-identity); an ad-hoc signature can't be notarized")
            if not config.notary_profile and not (
                    config.notary_apple_id and config.notary_team_id and config.notary_password):
                problems.append(
                    "--macos-notarize needs credentials: --macos-keychain-profile "
                    f"(see 'xcrun notarytool store-credentials'), or --macos-apple-id and "
                    f"--macos-team-id with the app-specific password in ${ENV_NOTARY_PASSWORD}")
        if config.macos_entitlements and not os.path.isfile(config.macos_entitlements):
            problems.append(f"entitlements file not found: {config.macos_entitlements}")
    elif platform.startswith("windows"):
        if config.windows_pfx and not os.path.isfile(config.windows_pfx):
            problems.append(f"certificate file not found: {config.windows_pfx}")
        if config.windows_pfx and config.windows_thumbprint:
            problems.append("give --windows-sign-pfx or --windows-sign-thumbprint, not both")
    return problems


def macos_sign_commands(app: str, binaries: list[str], config: SigningConfig,
                        entitlements: str | None) -> list[list[str]]:
    """``codesign`` commands: each Mach-O file in ``binaries``, deepest first, then ``app``."""
    base = ["codesign", "--force", "--sign", config.macos_identity,
            "--options", "runtime", "--timestamp"]
    ordered = sorted(binaries, key=lambda p: (-p.count(os.sep), p))
    commands = [[*base, path] for path in ordered]
    top = [*base]
    if entitlements:
        top += ["--entitlements", entitlements]
    commands.append([*top, app])
    return commands


def macos_notarize_commands(app: str, archive: str, config: SigningConfig) -> list[list[str]]:
    if config.notary_profile:
        creds = ["--keychain-profile", config.notary_profile]
    else:
        creds = ["--apple-id", config.notary_apple_id or "", "--team-id", config.notary_team_id or "",
                 "--password", config.notary_password or ""]
    return [["ditto", "-c", "-k", "--keepParent", app, archive],
            ["xcrun", "notarytool", "submit", archive, "--wait", *creds],
            ["xcrun", "stapler", "staple", app],
            ["xcrun", "stapler", "validate", app],
            ["codesign", "--verify", "--deep", "--strict", "--verbose=2", app]]


def windows_sign_command(path: str, config: SigningConfig) -> list[str]:
    cmd = [config.signtool, "sign", "/fd", "SHA256"]
    if config.windows_pfx:
        cmd += ["/f", config.windows_pfx]
        if config.windows_pfx_password:
            cmd += ["/p", config.windows_pfx_password]
    elif config.windows_thumbprint:
        cmd += ["/sha1", config.windows_thumbprint]
    cmd += config.windows_sign_args
    if config.windows_timestamp_url:
        cmd += ["/tr", config.windows_timestamp_url, "/td", "SHA256"]
    return [*cmd, path]


def redact(cmd: list[str], config: SigningConfig) -> str:
    """The command as printed: secrets hidden."""
    secrets = {s for s in (config.notary_password, config.windows_pfx_password) if s}
    return " ".join("***" if part in secrets else (f'"{part}"' if " " in part else part)
                    for part in cmd)


def run(cmd: list[str], config: SigningConfig) -> None:
    print("+", redact(cmd, config))
    try:
        subprocess.run(cmd, check=True)
    except FileNotFoundError:
        raise SystemExit(f"{cmd[0]}: not found"
                         + (" (install the Windows SDK, or pass --signtool PATH)"
                            if cmd[0] == config.signtool else ""))
    except subprocess.CalledProcessError as e:
        raise SystemExit(f"{cmd[0]} failed (exit {e.returncode})")


def sign_macos(app: str, binaries: list[str], config: SigningConfig) -> None:
    """Developer ID signing (hardened runtime) of ``app``; ad-hoc is :func:`sign_macos_ad_hoc`."""
    with tempfile.TemporaryDirectory() as tmp:
        entitlements = config.macos_entitlements
        if not entitlements:
            entitlements = os.path.join(tmp, "entitlements.plist")
            with open(entitlements, "w", encoding="utf-8") as f:
                f.write(DEFAULT_ENTITLEMENTS)
        for cmd in macos_sign_commands(app, binaries, config, entitlements):
            run(cmd, config)


def sign_macos_ad_hoc(app: str) -> None:
    subprocess.run(["codesign", "--force", "--deep", "--sign", AD_HOC, app], check=True)


def notarize_macos(app: str, config: SigningConfig) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        archive = os.path.join(tmp, os.path.basename(app) + ".zip")
        for cmd in macos_notarize_commands(app, archive, config):
            run(cmd, config)


def sign_windows(app_dir: str, exe_name: str, config: SigningConfig) -> None:
    exe = os.path.join(app_dir, exe_name + ".exe")
    if not os.path.isfile(exe):
        raise SystemExit(f"{exe} not found; nothing to sign")
    if shutil.which(config.signtool) is None and not os.path.isfile(config.signtool):
        raise SystemExit(f"{config.signtool} not found (install the Windows SDK, "
                         "or pass --signtool PATH)")
    run(windows_sign_command(exe, config), config)
    run([config.signtool, "verify", "/pa", exe], config)
