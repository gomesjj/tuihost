from tuihost import __version__
from tuihost.wheelhouse import pip_wheel_command


def test_pip_wheel_command_from_checkout():
    cmd = pip_wheel_command("out", "/src/tuihost", ["/src/app"], python="py")
    assert cmd[:4] == ["py", "-m", "pip", "wheel"]
    assert "--prefer-binary" in cmd
    assert cmd[cmd.index("--wheel-dir") + 1] == "out"
    assert cmd[cmd.index("/src/tuihost[build]") + 1] == "/src/app"
    assert cmd[-3:] == ["pip", "setuptools", "wheel"]


def test_pip_wheel_command_from_index():
    cmd = pip_wheel_command("out", None, [], python="py")
    assert f"tuihost[build]=={__version__}" in cmd
