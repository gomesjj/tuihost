from pathlib import Path

import pytest

from tuihost import notices

MIT_TEXT = "MIT License\n\nCopyright (c) 2026 Someone"


def _dist(root: Path, name, version="1.0", headers=(), files=None):
    info = root / f"{name}-{version}.dist-info"
    info.mkdir(parents=True)
    meta = ["Metadata-Version: 2.4", f"Name: {name}", f"Version: {version}", *headers]
    (info / "METADATA").write_text("\n".join(meta) + "\n")
    for rel, text in (files or {}).items():
        (info / rel).parent.mkdir(parents=True, exist_ok=True)
        (info / rel).write_text(text)
    return info


def test_license_sources(tmp_path):
    named = _dist(tmp_path, "named", headers=["License-Expression: MIT", "License-File: LICENSE"],
                  files={"licenses/LICENSE": MIT_TEXT})
    scanned = _dist(tmp_path, "scanned", headers=["License: Apache-2.0"],
                    files={"COPYING.txt": "Apache text"})
    templated = _dist(tmp_path, "templated", headers=["Classifier: License :: OSI Approved :: "
                                                      "BSD License", "License: BSD-3-Clause"])
    sibling = _dist(tmp_path, "pyobjc-framework-Quartz", headers=["License: MIT"])
    family = _dist(tmp_path, "pyobjc-core", files={"LICENSE.txt": "PyObjC MIT text"})
    checkout = tmp_path / "src"
    checkout.mkdir()
    (checkout / "LICENSE").write_text("checkout text")
    editable = _dist(tmp_path, "editable")

    comps, missing = notices.gather([named, scanned, templated, sibling, family, editable],
                                    source_dirs={str(editable): checkout})
    text = {c.name: c.text for c in comps}
    assert missing == []
    assert text["named"] == MIT_TEXT
    assert text["scanned"] == "Apache text"
    assert "BSD 3-Clause License" in text["templated"] and "declares" in text["templated"]
    assert text["pyobjc-framework-Quartz"] == "PyObjC MIT text"
    assert text["editable"] == "checkout text"
    assert [c.name for c in comps] == sorted(text, key=str.lower)


def test_missing_license_is_fatal_unless_allowed(tmp_path):
    bare = _dist(tmp_path, "bare", headers=["License: Proprietary"])
    out = tmp_path / "out" / notices.FILENAME
    with pytest.raises(notices.NoticesError) as e:
        notices.write_notices(out, "App", [bare], [("Font (OFL)", tmp_path / "nope.txt")])
    assert e.value.missing == ["bare 1.0", f"Font (OFL) (missing file: {tmp_path / 'nope.txt'})"]
    assert not out.exists()

    comps, missing = notices.write_notices(out, "App", [bare], allow_missing=True)
    assert comps == [] and missing == ["bare 1.0"]
    assert out.exists()


def test_render_groups_identical_texts(tmp_path):
    a = _dist(tmp_path, "alpha", headers=["License-Expression: MIT"], files={"LICENSE": MIT_TEXT})
    b = _dist(tmp_path, "beta", "2.0", headers=["License-Expression: MIT"],
              files={"LICENSE": MIT_TEXT})
    extra = tmp_path / "OFL.txt"
    extra.write_text("OFL text")
    out = tmp_path / notices.FILENAME
    notices.write_notices(out, "F5 Browser", [a, b], [("Noto fonts (OFL)", extra)])
    text = out.read_text()
    assert text.startswith("=" * 80 + "\nTHIRD-PARTY SOFTWARE NOTICES")
    assert "F5 Browser bundles" in text
    assert text.count(MIT_TEXT) == 1
    assert "  - alpha 1.0 — MIT\n  - beta 2.0 — MIT\n" in text
    assert "Noto fonts (OFL)\n" in text and "OFL text" in text


def test_ghostty_license_is_packaged():
    assert "Mitchell Hashimoto" in notices.GHOSTTY_LICENSE.read_text()
