import sys

import pytest

from tuihost import bundle


@pytest.fixture
def env(monkeypatch):
    for name in (bundle.CHILD_ENV, bundle.DISABLE_ENV, bundle.BACKEND_ENV):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def _main(code=None, calls=None):
    def main():
        if calls is not None:
            calls.append(1)
        return code
    return main


def test_child_runs_main_and_drops_marker(env):
    import os

    env.setenv(bundle.CHILD_ENV, "1")
    assert bundle.run(_main(3), title="T", exit=False) == 3
    assert bundle.CHILD_ENV not in os.environ


@pytest.mark.parametrize("setup", ["disable", "no-gui-platform"])
def test_runs_main_directly_without_window(env, setup):
    calls = []
    if setup == "disable":
        env.setenv(bundle.DISABLE_ENV, "1")
    else:
        env.setattr("tuihost.cli.default_backend", lambda: "tui")
    assert bundle.run(_main(None, calls), title="T", exit=False) == 0
    assert calls == [1]


def test_host_relaunches_self_as_child(env):
    seen = {}

    def fake_run(config, backend):
        seen.update(config=config, backend=backend)
        return 5

    env.setattr("tuihost.cli.default_backend", lambda: "gui")
    env.setattr("tuihost.run", fake_run)
    env.setattr(bundle, "self_command", lambda: ["/app/F5 Browser", "--x"])
    calls = []
    assert bundle.run(_main(0, calls), title="F5 Browser", cols=100, exit=False) == 5
    config = seen["config"]
    assert seen["backend"] == "gui" and calls == []
    assert config.argv == ["/app/F5 Browser", "--x"]
    assert config.env == {bundle.CHILD_ENV: "1"}
    assert (config.title, config.cols) == ("F5 Browser", 100)


def test_missing_terminal_without_tty_fails(env):
    from tuihost.app import TerminalUnavailable

    def fake_run(config, backend):
        raise TerminalUnavailable("embedded terminal unavailable: libghostty-vt not found")

    env.setenv(bundle.BACKEND_ENV, "gui")
    env.setattr("tuihost.run", fake_run)
    env.setattr(sys, "stdin", None)
    calls = []
    assert bundle.run(_main(0, calls), title="T", exit=False) == 2
    assert calls == []


def test_self_command_from_source(env):
    env.setattr(sys, "orig_argv", ["/usr/bin/python3", "-X", "dev", "gui.py", "--debug"])
    env.setattr(sys, "argv", ["gui.py", "--debug"])
    assert bundle.self_command() == ["/usr/bin/python3", "-X", "dev", "gui.py", "--debug"]
    env.setattr(sys, "orig_argv", ["/usr/bin/python3", "-m", "f5_browser.gui"])
    env.setattr(sys, "argv", ["/src/f5_browser/gui.py"])
    assert bundle.self_command() == ["/usr/bin/python3", "-m", "f5_browser.gui"]


def test_self_command_compiled(env):
    from types import SimpleNamespace

    exe = "/Applications/F5 Browser.app/Contents/MacOS/f5-browser"
    env.setattr(bundle, "is_compiled", lambda: True)
    env.setattr(sys, "executable", "/Applications/F5 Browser.app/Contents/MacOS/python")
    env.setattr(sys, "argv", [exe, "--debug"])
    assert bundle.self_command() == [exe, "--debug"]  # fallback: argv[0]
    env.setitem(bundle.__dict__, "__compiled__",
                SimpleNamespace(original_argv0=None, process_exe=exe + "-real"))
    assert bundle.self_command() == [exe + "-real", "--debug"]


def _build_args(*extra):
    from tuihost.build import parse_args

    return parse_args(["f5_browser/gui.py", "--name", "F5 Browser", "--package", "f5_browser",
                       "--icon", "icon.file", "--version", "2.0.9-rc1", "--python", "py",
                       *extra])


def test_build_command_macos():
    from tuihost.build import app_path, nuitka_command

    args = _build_args("--", "--jobs=2")
    cmd = nuitka_command(args, "macos", "/venv/puikit/_bin/libghostty-vt.dylib")
    assert cmd[:4] == ["py", "-m", "nuitka", "--mode=app"]
    for opt in ("--output-filename=f5-browser", "--include-package-data=puikit",
                "--include-package-data=f5_browser",
                "--include-data-files=/venv/puikit/_bin/libghostty-vt.dylib"
                "=puikit/_bin/libghostty-vt.dylib",
                "--noinclude-custom-mode=objc:bytecode",
                "--noinclude-custom-mode=PyObjCTools:bytecode",
                "--macos-app-name=F5 Browser",
                "--macos-signed-app-name=com.tuihost.f5-browser",
                "--macos-app-version=2.0.9-rc1", "--macos-app-icon=icon.file"):
        assert opt in cmd
    assert cmd[-2:] == ["--jobs=2", "f5_browser/gui.py"]
    assert not any(c.startswith("--windows") for c in cmd)
    assert "--output-folder-name=F5 Browser" in cmd
    assert app_path(args, "macos") == "dist/F5 Browser.app"
    with_notices = nuitka_command(args, "macos", None, "dist/THIRD_PARTY_NOTICES.txt")
    assert "--include-data-files=dist/THIRD_PARTY_NOTICES.txt=THIRD_PARTY_NOTICES.txt" in with_notices


def test_build_command_windows():
    from tuihost.build import nuitka_command

    cmd = nuitka_command(_build_args(), "windows-x64", r"C:\venv\puikit\_bin\ghostty-vt.dll")
    for opt in ("--mode=standalone", "--windows-console-mode=hide", "--output-folder-name=f5-browser",
                "--product-name=F5 Browser", "--product-version=2.0.9",
                "--file-version=2.0.9", "--windows-icon-from-ico=icon.file"):
        assert opt in cmd
    assert not any(c.startswith("--macos") for c in cmd)


def test_host_failure_keeps_traceback(env, capsys):
    def fake_run(config, backend):
        raise RuntimeError("super(): arg[0] deleted")

    env.setenv(bundle.BACKEND_ENV, "gui")
    env.setattr("tuihost.run", fake_run)
    env.setattr(sys, "stdin", None)
    assert bundle.run(_main(0), title="T", exit=False) == 2
    err = capsys.readouterr().err
    assert "host window failed" in err and "Traceback" in err and "arg[0] deleted" in err


def test_build_excludes_unused_modules_and_data():
    from tuihost.build import nuitka_command

    mac = nuitka_command(_build_args(), "macos", "/x/libghostty-vt.dylib")
    for opt in ("--nofollow-import-to=PIL", "--nofollow-import-to=puikit.backends.vt_backend",
                "--nofollow-import-to=puikit.backends.windows_backend",
                "--noinclude-data-files=puikit/fonts/*CJK*",
                "--noinclude-data-files=puikit/backends/web/*",
                "--macos-app-macos-min-version=15.0"):
        assert opt in mac
    assert "--nofollow-import-to=puikit.backends.macos_backend" not in mac
    win = nuitka_command(_build_args(), "windows-x64", r"C:\x\ghostty-vt.dll")
    assert "--nofollow-import-to=puikit.backends.macos_backend" in win
    assert "--nofollow-import-to=puikit.backends.windows_backend" not in win
    kept = nuitka_command(_build_args("--keep-cjk-fonts", "--macos-min", "14.0"), "macos", None)
    assert "--noinclude-data-files=puikit/fonts/*CJK*" not in kept
    assert "--macos-app-macos-min-version=14.0" in kept


def test_parse_otool_min():
    from tuihost.build import parse_otool_min

    out = """
/x (architecture x86_64):
Load command 9
      cmd LC_VERSION_MIN_MACOSX
  cmdsize 16
  version 10.13
      sdk 14.0
/x (architecture arm64):
Load command 10
      cmd LC_BUILD_VERSION
  cmdsize 32
 platform 1
    minos 11.0
      sdk 14.2
"""
    assert parse_otool_min(out) == "11.0"
    assert parse_otool_min("      cmd LC_BUILD_VERSION\n    minos 26.0\n") == "26.0"
    assert parse_otool_min("nothing") is None


def _otool(*commands):
    """``otool -l``-style listing: (cmd, key, value) load commands."""
    return "\n".join(f"Load command {i}\n          cmd {cmd}\n      cmdsize 56\n"
                     f"         {key} {value} (offset 24)"
                     for i, (cmd, key, value) in enumerate(commands))


def test_parse_load_commands():
    from tuihost.build import parse_load_commands

    out = _otool(("LC_ID_DYLIB", "name", "/build/dir/libself.dylib"),
                 ("LC_LOAD_DYLIB", "name", "@rpath/lib a.dylib"),
                 ("LC_LOAD_WEAK_DYLIB", "name", "/opt/x/libweak.dylib"),
                 ("LC_RPATH", "path", "@loader_path/../lib"),
                 ("LC_RPATH", "path", "@loader_path/../lib"))
    assert parse_load_commands(out) == ({"@rpath/lib a.dylib": False,
                                         "/opt/x/libweak.dylib": True},
                                        ["@loader_path/../lib"])


def test_check_self_contained(tmp_path):
    from tuihost.build import check_self_contained

    app = tmp_path / "F5 Browser.app"
    macos = app / "Contents" / "MacOS"
    (macos / "lib").mkdir(parents=True)
    exe, lib = macos / "f5-browser", macos / "lib" / "libfoo.dylib"
    exe.write_bytes(b"")
    lib.write_bytes(b"")
    external = tmp_path / "opt" / "libssl.dylib"
    external.parent.mkdir()
    external.write_bytes(b"")
    listings = {
        str(exe): _otool(("LC_LOAD_DYLIB", "name", "@rpath/libfoo.dylib"),
                         ("LC_LOAD_DYLIB", "name", "@executable_path/lib/libfoo.dylib"),
                         ("LC_LOAD_DYLIB", "name", "/usr/lib/libSystem.B.dylib"),
                         ("LC_LOAD_DYLIB", "name", str(external)),
                         ("LC_LOAD_WEAK_DYLIB", "name", "@rpath/liboptional.dylib"),
                         ("LC_RPATH", "path", "/opt/homebrew/lib"),
                         ("LC_RPATH", "path", "@loader_path/lib")),
        str(lib): _otool(("LC_ID_DYLIB", "name", "/build/libfoo.dylib"),
                         ("LC_LOAD_DYLIB", "name", "@loader_path/libgone.dylib")),
    }
    assert check_self_contained(str(app), listings) == [
        ("Contents/MacOS/f5-browser", str(external), str(external)),
        ("Contents/MacOS/lib/libfoo.dylib", "@loader_path/libgone.dylib", None),
    ]
