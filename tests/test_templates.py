import os
import subprocess

import pytest

from tuihost.templates import copy_templates


def test_copy_templates(tmp_path):
    written = copy_templates("all", str(tmp_path))
    assert sorted(os.path.basename(p) for p in written) == ["build_macos.sh", "build_windows.ps1"]
    assert os.access(tmp_path / "build_macos.sh", os.X_OK)
    with pytest.raises(SystemExit):
        copy_templates("macos", str(tmp_path))
    copy_templates("macos", str(tmp_path), force=True)


def test_macos_template_is_valid_bash(tmp_path):
    copy_templates("macos", str(tmp_path))
    subprocess.run(["bash", "-n", str(tmp_path / "build_macos.sh")], check=True)
