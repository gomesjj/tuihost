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

    def __init__(self, argv=None, *, on_exit=None, **kwargs):
        self.argv = argv
        self.on_exit = on_exit
        self.closed = False
        _FakeTerminal.instances.append(self)

    def draw(self, ctx):
        pass

    def handle_event(self, event):
        if event.key and event.key.startswith("exit"):
            self.on_exit(int(event.key[4:]))
            return True
        return False

    def close(self):
        self.closed = True


@pytest.fixture
def host(monkeypatch):
    import puikit.widgets.terminal_view as tv
    from puikit.backends.memory_backend import MemoryBackend

    import tuihost._terminal as host_terminal
    import tuihost.app as app

    backend = MemoryBackend()

    monkeypatch.setattr(tv, "available", lambda: None)
    monkeypatch.setattr(host_terminal, "HostTerminalView", _FakeTerminal)
    monkeypatch.setattr(app, "create_backend", lambda name, **kw: backend)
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
