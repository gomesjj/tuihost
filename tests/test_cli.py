import pytest
from puikit.widgets import Widget

from tuihost.app import backend_kwargs
from tuihost.cli import parse_args
from tuihost.config import HostConfig


def test_defaults_run_shell():
    _, config = parse_args([])
    assert config.argv == []
    assert (config.cols, config.rows) == (120, 36)
    assert config.keep_open == "on-error"


def test_command_after_double_dash_keeps_its_options():
    backend, config = parse_args(
        ["--backend", "GUI", "--title", "F5", "--", "f5-browser", "--debug"])
    assert backend == "gui"
    assert config.title == "F5"
    assert config.argv == ["f5-browser", "--debug"]


def test_command_without_double_dash():
    _, config = parse_args(["--cols", "100", "htop", "-d", "5"])
    assert config.cols == 100
    assert config.argv == ["htop", "-d", "5"]


def test_env_pairs():
    _, config = parse_args(["--env", "A=1", "--env", "B=x=y"])
    assert config.env == {"A": "1", "B": "x=y"}


@pytest.mark.parametrize("args", [["--env", "NOEQUALS"], ["--cols", "5"],
                                  ["--keep-open", "sometimes"]])
def test_invalid_args_exit(args):
    with pytest.raises(SystemExit):
        parse_args(args)


@pytest.mark.parametrize("policy,code,closes", [
    ("on-error", 0, True), ("on-error", 1, False), ("on-error", None, False),
    ("close", 1, True), ("always", 0, False),
])
def test_should_close(policy, code, closes):
    assert HostConfig(keep_open=policy).should_close(code) is closes


def test_backend_kwargs_size_only_for_windowed_backends():
    config = HostConfig(cols=100, rows=30, title="T", font_size=16)
    gui = backend_kwargs("gui", config)
    assert (gui["width"], gui["height"], gui["title"]) == (100, 30, "T")
    assert gui["base_font"].size == 16
    assert backend_kwargs("tui", config) == {}


class _FakeTerminal(Widget):
    """Stands in for TerminalView (libghostty-vt is not available everywhere).
    Key ``exitN`` makes the "child" exit with code N."""

    focusable = True
    instances: list = []

    def __init__(self, argv=None, *, on_exit=None, env=None, **kwargs):
        self.argv = argv
        self.env = env
        self.on_exit = on_exit
        self.closed = False
        self._proc = object()  # running
        self._exited = False
        self.child_in_foreground = None
        _FakeTerminal.instances.append(self)

    def draw(self, ctx):
        pass

    def handle_event(self, event):
        if event.key and event.key.startswith("exit"):
            self._exited = int(event.key[4:])
            self.on_exit(self._exited)
            return True
        return False

    def close(self):
        self.closed = True


@pytest.fixture
def host(monkeypatch, tmp_path):
    import puikit.widgets.terminal_view as tv
    from puikit.backends.memory_backend import MemoryBackend

    import tuihost._terminal as host_terminal
    import tuihost.app as app

    backend = MemoryBackend()

    monkeypatch.setattr(tv, "available", lambda: None)
    monkeypatch.setattr(host_terminal, "HostTerminalView", _FakeTerminal)
    monkeypatch.setattr(app, "create_backend", lambda name, **kw: backend)
    monkeypatch.setattr(app, "IS_MAC", True)
    monkeypatch.setattr("tuihost.state.state_dir", lambda: str(tmp_path))
    _FakeTerminal.instances.clear()
    return backend


def _key(key, *mods):
    from puikit import Event, EventType

    return Event(type=EventType.KEY, key=key, modifiers=frozenset(mods))


def test_clean_exit_closes_window_and_child(host):
    from tuihost.app import run

    host.feed_event(_key("exit0"))
    host.feed_event(_key("never-reached"))
    assert run(HostConfig(argv=["true"]), "memory") == 0
    term = _FakeTerminal.instances[0]
    assert term.argv == ["true"] and term.closed
    assert len(host._events) == 1


def test_error_exit_keeps_window_until_cmd_q(host):
    from tuihost.app import run

    host.feed_event(_key("exit3"))
    host.feed_event(_key("q", "cmd"))
    host.feed_event(_key("never-reached"))
    assert run(HostConfig(), "memory") == 3
    assert _FakeTerminal.instances[0].argv is None  # default shell
    assert len(host._events) == 1


def test_size_report_callback_reports_encoder_cell_size():
    import ctypes as C

    from tuihost._terminal import OPT_SIZE, SizeReportSize, install_size_reports

    class _Lib:
        def __init__(self):
            self.set_calls = []

        def ghostty_terminal_set(self, handle, opt, cb):
            self.set_calls.append(opt)

        def ghostty_terminal_get(self, handle, key, out):
            return -1  # no live value: fall back to the Python-side size

    class _Term:
        _h = None
        cols, rows = 132, 40

        def __init__(self):
            self._lib = _Lib()

    term = _Term()
    install_size_reports(term)
    install_size_reports(term)  # idempotent
    assert term._lib.set_calls == [OPT_SIZE]

    size = SizeReportSize()
    assert term._cb_size(None, None, C.pointer(size)) is True
    assert (size.columns, size.rows, size.cell_width, size.cell_height) == (132, 40, 10, 20)
    assert term._cb_size(None, None, None) is False


@pytest.mark.parametrize("key,mods,mac,action", [
    ("n", {"cmd"}, True, "new_window"), ("t", {"cmd"}, True, "new_shell"),
    ("w", {"cmd"}, True, "close_window"), ("n", {"cmd", "shift"}, True, None),
    ("n", {"ctrl", "shift"}, False, "new_window"), ("w", {"ctrl", "shift"}, False, "close_window"),
    ("n", {"ctrl"}, False, None),
    ("=", {"cmd"}, True, "bigger"), ("+", {"cmd", "shift"}, True, "bigger"),
    ("-", {"cmd"}, True, "smaller"), ("0", {"cmd"}, True, "reset"),
    ("q", {"cmd"}, True, "quit"), ("=", {"ctrl"}, True, None),
    ("-", {"ctrl"}, False, "smaller"), ("q", {"ctrl"}, False, None),
    ("=", set(), False, None), ("c", {"cmd"}, True, None),
])
def test_host_action(key, mods, mac, action):
    from tuihost.app import host_action

    assert host_action(_key(key, *mods), mac=mac) == action


def test_window_title():
    config = HostConfig(title="F5 Browser")
    assert config.window_title("") == "F5 Browser"
    assert config.window_title("F5 Browser") == "F5 Browser"
    assert config.window_title("vim") == "F5 Browser — vim"
    assert HostConfig(title="X", follow_title=False).window_title("vim") == "X"


@pytest.mark.parametrize("args,name", [
    (["--title", "F5 Browser"], "tuihost.f5-browser"),
    (["--title", "F5 Browser", "--cols", "100"], None),
    (["--no-remember"], None),
])
def test_frame_autosave_name(args, name):
    assert parse_args(args)[1].frame_autosave_name == name


def test_resolve_font_size(tmp_path):
    from tuihost import state
    from tuihost.app import resolve_font_size

    d = str(tmp_path)
    assert resolve_font_size(HostConfig(), d) is None
    state.save("tui-host", d, font_size=16)
    assert resolve_font_size(HostConfig(), d) == 16.0
    assert resolve_font_size(HostConfig(font_size=12), d) == 12
    assert resolve_font_size(HostConfig(remember_window=False), d) is None
    state.save("tui-host", d, font_size=500)
    assert resolve_font_size(HostConfig(), d) is None


def test_state_survives_corrupt_file(tmp_path):
    from tuihost import state

    (tmp_path / "state.json").write_text("{not json")
    assert state.load("a", str(tmp_path)) == {}
    state.save("a", str(tmp_path), font_size=13)
    state.save("b", str(tmp_path), font_size=15)
    assert state.load("a", str(tmp_path)) == {"font_size": 13}


def test_zoom_is_remembered(host, tmp_path):
    from tuihost import state
    from tuihost.app import run

    host.feed_event(_key("=", "cmd"))
    host.feed_event(_key("=", "cmd"))
    host.feed_event(_key("-", "cmd"))
    host.feed_event(_key("q", "cmd"))
    run(HostConfig(title="Zoom"), "memory")
    assert state.load("zoom", str(tmp_path)) == {"font_size": 15.0}


def test_fetcher_installs_windows_dll_from_zip(tmp_path):
    import io
    import zipfile

    from tuihost import fetch_libghostty as f

    asset = "ghostty-vt-1.0.1-x86_64-windows-gnu.zip"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("ghostty-vt-1.0.1-x86_64-windows-gnu/bin/ghostty-vt.dll", b"DLL")
    path = f.install(buf.getvalue(), "windows-x64", asset, str(tmp_path))
    assert open(path, "rb").read() == b"DLL"
    with pytest.raises(SystemExit, match="SHA-256 mismatch"):
        f.verify(b"x", f.PINS["1.0.1"]["windows-x64"][1], asset)


def test_fetcher_reads_puikit_version():
    from tuihost import fetch_libghostty as f

    import puikit._ghostty as g

    assert f.declared_version(f.puikit_dir() + "/_ghostty.py") == g.LIBGHOSTTY_VERSION


@pytest.fixture
def multi(host, monkeypatch):
    """Run HostApp on the memory backend; ``scenario(app)`` replaces the event loop."""
    from tuihost.app import HostApp

    confirms = []

    def start(scenario, accept=True, **config):
        app = HostApp(HostConfig(argv=["f5-browser"], env={"X": "1"}, **config), "memory")

        def fake_confirm(session, message, button, then):
            confirms.append((session, message))
            if accept:
                then()

        monkeypatch.setattr(app, "_confirm", fake_confirm)
        host.run_event_loop = lambda handler: scenario(app, handler)
        app.run()
        return app

    start.confirms = confirms
    start.backend = host
    return start


def test_new_app_and_shell_windows(multi):
    seen = {}

    def scenario(app, handler):
        handler(_key("n", "cmd"))
        handler(_key("t", "cmd"))
        seen["sessions"] = [(s.kind, s.is_main) for s in app.sessions]

    multi(scenario)
    assert seen["sessions"] == [("app", True), ("app", False), ("shell", False)]
    main, app2, shell = _FakeTerminal.instances
    assert main.argv == app2.argv == ["f5-browser"] and app2.env["X"] == "1"
    assert shell.argv is None and shell.env is None
    assert len(multi.backend.windows) == 2


def test_close_asks_while_running_and_main_is_reused(multi):
    seen = {}

    def scenario(app, handler):
        handler(_key("n", "cmd"))
        main = app.sessions[0]
        app.request_close(main)           # running app: asks, then closes
        seen["after_close"] = ([s.is_main for s in app.sessions],
                               multi.backend.is_main_window_visible())
        app.new_window("app")             # reuses the hidden main window
        seen["reused"] = (app.sessions[-1].is_main, multi.backend.is_main_window_visible())

    multi(scenario)
    assert len(multi.confirms) == 1 and "still running" in multi.confirms[0][1]
    assert seen["after_close"] == ([False], False)
    assert seen["reused"] == (True, True)
    assert len(multi.backend.windows) == 1


def test_idle_shell_closes_without_asking(multi):
    def scenario(app, handler):
        shell = app.new_window("shell")
        shell.term.child_in_foreground = True   # shell at its prompt
        app.request_close(shell)
        busy = app.new_window("shell")
        busy.term.child_in_foreground = False   # running a command
        app.request_close(busy)

    multi(scenario)
    assert len(multi.confirms) == 1 and "A program is still running" in multi.confirms[0][1]


def test_quit_asks_once_for_all_running_sessions(multi):
    def scenario(app, handler):
        handler(_key("n", "cmd"))
        handler(_key("q", "cmd"))

    app = multi(scenario, accept=False)
    assert len(multi.confirms) == 1 and "2 sessions" in multi.confirms[0][1]
    assert not app._quitting


def test_closing_last_window_quits(multi):
    seen = {}

    def scenario(app, handler):
        handler(_key("n", "cmd"))
        for session in list(app.sessions):
            app.close_session(session)
        seen["quit"] = multi.backend._quit_requested

    multi(scenario, confirm_close=False)
    assert seen["quit"] is True


def test_shell_window_closes_on_any_exit(multi):
    seen = {}

    def scenario(app, handler):
        shell = app.new_window("shell")
        shell.term.handle_event(_key("exit1"))      # non-zero: still closes
        seen["shell_open"] = shell in app.sessions
        main = app.sessions[0]
        main.term.handle_event(_key("exit1"))       # hosted program: kept open
        seen["main_open"] = main in app.sessions

    multi(scenario)
    assert seen == {"shell_open": False, "main_open": True}


def test_text_input_follows_key_window():
    from tuihost.window import route_text_input_to_key_window

    calls = []

    class View:
        def __init__(self, name):
            self.name = name

        def _sync_input_context(self):
            calls.append(("sync", self.name))

    class Backend:
        _view = View("main")

        def begin_text_input(self):
            calls.append(("begin",))

        def end_text_input(self):
            calls.append(("end",))

    be, key = Backend(), {"view": View("second")}
    assert route_text_input_to_key_window(be, key_responder=lambda: key["view"])
    be.begin_text_input()
    be.end_text_input()
    key["view"] = be._view            # main window has the keyboard: PuiKit already synced it
    be.begin_text_input()
    assert calls == [("begin",), ("sync", "second"), ("end",), ("sync", "second"), ("begin",)]
