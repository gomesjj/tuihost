import sys
from pathlib import Path

import pytest

from tuihost import deps


def _dist(site: Path, name, version, requires=(), top=None, direct_url=None):
    info = site / f"{name.replace('-', '_')}-{version}.dist-info"
    info.mkdir(parents=True)
    lines = ["Metadata-Version: 2.1", f"Name: {name}", f"Version: {version}",
             *(f"Requires-Dist: {r}" for r in requires)]
    (info / "METADATA").write_text("\n".join(lines) + "\n")
    (info / "top_level.txt").write_text((top or name.replace("-", "_")) + "\n")
    if direct_url:
        (info / "direct_url.json").write_text(direct_url)
    return info


@pytest.fixture
def site(tmp_path, monkeypatch):
    """A site-packages holding only the fake distributions, as the build venv."""
    deps._packaging()  # import packaging before sys.path is narrowed
    site = tmp_path / "site"
    site.mkdir()
    _dist(site, "fakeapp", "1.0", ["fakelib>=2", "devonly; extra == 'dev'",
                                   "winonly; sys_platform == 'never'", "fakeimg"])
    _dist(site, "fakelib", "2.1")
    _dist(site, "fakeimg", "1.0", top="FakeImg")
    _dist(site, "tuihost", "0.1.0", ["puikit>=1.36,<1.37"])
    monkeypatch.setattr(sys, "path", [str(site)] + [p for p in sys.path
                                                    if "site-packages" not in p])
    monkeypatch.delenv(deps.ALLOW_LOCAL_ENV, raising=False)
    return site


def test_report_closure(site):
    _dist(site, "puikit", "1.36.0")
    r = deps.report(["fakeapp"], ["FakeImg"])
    assert r["first_party"] == ["fakeapp", "tuihost"]
    # extras-only, off-platform and excluded-from-the-build deps are not shipped
    assert [d["name"] for d in r["third_party"]] == ["fakelib", "puikit"]
    assert r["excluded"] == ["fakeimg"]
    assert r["problems"] == []
    assert r["third_party"][1]["dist_info"].endswith("puikit-1.36.0.dist-info")


def test_report_refuses_version_outside_requirement(site):
    _dist(site, "puikit", "1.37.0")
    problems = deps.report(["fakeapp"])["problems"]
    assert problems == ["puikit 1.37.0 does not satisfy puikit<1.37,>=1.36 (from tuihost)"]


def test_report_refuses_local_puikit_unless_allowed(site, tmp_path, monkeypatch):
    checkout = tmp_path / "puikit-src"
    checkout.mkdir()
    _dist(site, "puikit", "1.36.0", direct_url='{"url": "file://%s", "dir_info": '
                                               '{"editable": true}}' % checkout)
    r = deps.report(["fakeapp"])
    assert len(r["problems"]) == 1 and "puikit 1.36.0 is not from a package index" in r["problems"][0]
    assert f"{deps.ALLOW_LOCAL_ENV}=puikit" in r["problems"][0]

    monkeypatch.setenv(deps.ALLOW_LOCAL_ENV, "fakelib, PuiKit")
    r = deps.report(["fakeapp"])
    assert r["problems"] == []
    assert "bundled anyway" in r["warnings"][0]
    puikit = next(d for d in r["third_party"] if d["name"] == "puikit")
    assert puikit["source_dir"] == str(checkout)


def test_report_app_not_installed(site):
    _dist(site, "puikit", "1.36.0")
    assert "'nothere' is not installed" in deps.report(["nothere"])["problems"][0]


def test_host_requirements_match_pyproject():
    tomllib = pytest.importorskip("tomllib")
    pyproject = Path(__file__).parents[1] / "pyproject.toml"
    project = tomllib.loads(pyproject.read_text())["project"]
    assert list(deps.HOST_REQUIREMENTS) == project["dependencies"]
