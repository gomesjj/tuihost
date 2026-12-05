import pytest

from tuihost import signing
from tuihost.build import parse_args


def _config(*argv):
    args = parse_args(["gui.py", "--name", "Demo App", *argv])
    return signing.from_args(args)


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in (signing.ENV_MACOS_IDENTITY, signing.ENV_NOTARY_PROFILE,
                 signing.ENV_NOTARY_APPLE_ID, signing.ENV_NOTARY_TEAM_ID,
                 signing.ENV_NOTARY_PASSWORD, signing.ENV_WINDOWS_PFX,
                 signing.ENV_WINDOWS_PFX_PASSWORD):
        monkeypatch.delenv(name, raising=False)


def test_default_is_ad_hoc_and_unsigned():
    config = _config()
    assert config.macos_ad_hoc and not config.windows_enabled
    assert signing.validate(config, "macos") == []
    assert signing.validate(config, "windows-x64") == []


def test_identity_from_environment(monkeypatch):
    monkeypatch.setenv(signing.ENV_MACOS_IDENTITY, "Developer ID Application: X (T1)")
    assert not _config().macos_ad_hoc
    assert _config("--macos-sign-identity", "other").macos_identity == "other"


def test_notarize_needs_identity_and_credentials():
    problems = signing.validate(_config("--macos-notarize"), "macos")
    assert len(problems) == 2
    ok = _config("--macos-notarize", "--macos-sign-identity", "ID",
                 "--macos-keychain-profile", "prof")
    assert signing.validate(ok, "macos") == []


def test_notarize_with_apple_id_needs_password(monkeypatch):
    argv = ["--macos-notarize", "--macos-sign-identity", "ID",
            "--macos-apple-id", "a@b.c", "--macos-team-id", "T1"]
    assert signing.validate(_config(*argv), "macos")
    monkeypatch.setenv(signing.ENV_NOTARY_PASSWORD, "secret")
    assert signing.validate(_config(*argv), "macos") == []


def test_macos_sign_commands_inside_out():
    config = _config("--macos-sign-identity", "ID")
    cmds = signing.macos_sign_commands(
        "/d/App.app", ["/d/App.app/Contents/MacOS/app", "/d/App.app/Contents/MacOS/lib/x.dylib"],
        config, "/tmp/e.plist")
    assert cmds[0][-1].endswith("lib/x.dylib") and cmds[1][-1].endswith("MacOS/app")
    assert cmds[-1][-1] == "/d/App.app" and cmds[-1][-3:-1] == ["--entitlements", "/tmp/e.plist"]
    for cmd in cmds:
        assert ["--sign", "ID"] == cmd[cmd.index("--sign"):cmd.index("--sign") + 2]
        assert "runtime" in cmd and "--timestamp" in cmd


def test_notarize_commands_hide_password(monkeypatch):
    monkeypatch.setenv(signing.ENV_NOTARY_PASSWORD, "secret")
    config = _config("--macos-apple-id", "a@b.c", "--macos-team-id", "T1")
    cmds = signing.macos_notarize_commands("/d/App.app", "/t/App.zip", config)
    submit = cmds[1]
    assert "--password" in submit and "secret" in submit
    assert "secret" not in signing.redact(submit, config)
    assert cmds[2][:3] == ["xcrun", "stapler", "staple"]


def test_windows_sign_command(tmp_path, monkeypatch):
    pfx = tmp_path / "c.pfx"
    pfx.write_bytes(b"")
    monkeypatch.setenv(signing.ENV_WINDOWS_PFX_PASSWORD, "pw")
    config = _config("--windows-sign-pfx", str(pfx))
    assert config.windows_enabled and signing.validate(config, "windows-x64") == []
    cmd = signing.windows_sign_command("app.exe", config)
    assert cmd[:2] == ["signtool", "sign"]
    assert ["/f", str(pfx), "/p", "pw"] == cmd[cmd.index("/f"):cmd.index("/f") + 4]
    assert "/tr" in cmd and cmd[-1] == "app.exe"
    assert "pw" not in signing.redact(cmd, config)


def test_windows_thumbprint_and_extra_args():
    config = _config("--windows-sign-thumbprint", "AB12", "--windows-timestamp-url", "")
    cmd = signing.windows_sign_command("app.exe", config)
    assert "/sha1" in cmd and "/tr" not in cmd
    extra = _config("--windows-sign-args", "/dlib", "x.dll", "/dmdf", "m.json")
    assert extra.windows_enabled
    assert signing.windows_sign_command("a.exe", extra)[3:7] == ["SHA256", "/dlib", "x.dll", "/dmdf"]


def test_windows_pfx_missing_or_conflicting(tmp_path):
    missing = _config("--windows-sign-pfx", str(tmp_path / "none.pfx"))
    assert signing.validate(missing, "windows-x64")
    both = _config("--windows-sign-pfx", __file__, "--windows-sign-thumbprint", "AB")
    assert signing.validate(both, "windows-x64")
