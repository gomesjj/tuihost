"""Third-party notices for a built app: ``THIRD_PARTY_NOTICES.txt``.

    python -m tuihost.notices --title "F5 Browser" --output NOTICES.txt \\
        --dist-info <site-packages>/puikit-1.36.0.dist-info ... \\
        --extra "Noto Sans fonts (SIL Open Font License 1.1)=<puikit>/fonts/OFL.txt"

``tuihost.build`` runs this for every app, from the dependency closure
:mod:`tuihost.deps` reports, so an app ships a notices file listing what it
bundles. Stdlib only, no OS assumptions.

License text is taken from each ``.dist-info``: its ``License-File`` entries
(also under the PEP 639 ``licenses/`` directory), else any license-looking
file there, else the checkout an editable install came from. A distribution
shipping none borrows a same-family sibling's text (every
``pyobjc-framework-*`` reuses the MIT text of the one that ships it), else
the standard text of a declared MIT/ISC/BSD license. Anything still without
text fails the build unless ``allow_missing``. Identical texts are grouped;
the output is sorted and carries no timestamp.

Adapted from XeFM's ``tools/generate_third_party_notices.py``:

    MIT License, Copyright (c) 2026 craftware

    Permission is hereby granted, free of charge, to any person obtaining a copy
    of this software and associated documentation files (the "Software"), to
    deal in the Software without restriction, including without limitation the
    rights to use, copy, modify, merge, publish, distribute, sublicense, and/or
    sell copies of the Software, and to permit persons to whom the Software is
    furnished to do so, subject to the following conditions:

    The above copyright notice and this permission notice shall be included in
    all copies or substantial portions of the Software.

    THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
    IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
    FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
    AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
    LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING
    FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS
    IN THE SOFTWARE.
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from email.parser import Parser
from pathlib import Path

FILENAME = "THIRD_PARTY_NOTICES.txt"

#: libghostty-vt's license (Ghostty, MIT), shipped with tuihost: the release
#: zips ``tuihost.fetch_libghostty`` uses don't carry it.
GHOSTTY_LICENSE = Path(__file__).with_name("licenses") / "ghostty-LICENSE.txt"

_LICENSE_STEMS = ("license", "licence", "copying", "copyright", "notice", "authors")

_WARRANTY_MIT = """\
THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE."""

_MIT = f"""\
MIT License

Copyright (c) <year> <copyright holders>

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

{_WARRANTY_MIT}"""

_ISC = """\
ISC License

Copyright (c) <year> <copyright holders>

Permission to use, copy, modify, and/or distribute this software for any
purpose with or without fee is hereby granted, provided that the above
copyright notice and this permission notice appear in all copies.

THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES WITH
REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF MERCHANTABILITY AND
FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR ANY SPECIAL, DIRECT,
INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES WHATSOEVER RESULTING FROM LOSS
OF USE, DATA OR PROFITS, WHETHER IN AN ACTION OF CONTRACT, NEGLIGENCE OR OTHER
TORTIOUS ACTION, ARISING OUT OF OR IN CONNECTION WITH THE USE OR PERFORMANCE OF
THIS SOFTWARE."""

_BSD_HEAD = """\
Copyright (c) <year> <copyright holders>

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:

1. Redistributions of source code must retain the above copyright notice, this
   list of conditions and the following disclaimer.

2. Redistributions in binary form must reproduce the above copyright notice,
   this list of conditions and the following disclaimer in the documentation
   and/or other materials provided with the distribution.
"""

_BSD_CLAUSE3 = """
3. Neither the name of the copyright holder nor the names of its contributors
   may be used to endorse or promote products derived from this software
   without specific prior written permission.
"""

_BSD_WARRANTY = """
THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS" AND
ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED
WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE FOR
ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES
(INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES;
LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON
ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT
(INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS
SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE."""

#: SPDX id -> standard text, for a distribution declaring one but shipping none.
SPDX_TEMPLATES = {
    "MIT": _MIT,
    "ISC": _ISC,
    "BSD-2-Clause": "BSD 2-Clause License\n\n" + _BSD_HEAD + _BSD_WARRANTY,
    "BSD-3-Clause": "BSD 3-Clause License\n\n" + _BSD_HEAD + _BSD_CLAUSE3 + _BSD_WARRANTY,
}


class NoticesError(Exception):
    """Components without license text (the build stops)."""

    def __init__(self, missing: list[str]):
        self.missing = missing
        super().__init__("no license text for: " + ", ".join(missing))


@dataclass
class Component:
    name: str
    version: str
    label: str
    text: str


def spdx_id(label: str) -> str | None:
    """The templated SPDX id a license label names, or None (a bare "BSD"
    doesn't say how many clauses)."""
    text = (label or "").lower()
    if re.search(r"\bmit\b", text):
        return "MIT"
    if re.search(r"\bisc\b", text):
        return "ISC"
    if "bsd" in text:
        if "2" in text or "simplified" in text or "freebsd" in text:
            return "BSD-2-Clause"
        if "3" in text or "new" in text or "revised" in text:
            return "BSD-3-Clause"
    return None


def looks_like_license(filename: str) -> bool:
    lower = filename.lower()
    return (any(lower == s or lower.startswith((s + ".", s + "-", s + "_"))
                for s in _LICENSE_STEMS)
            or lower.endswith((".license", ".licence")))


def read_text(path: Path) -> str:
    data = path.read_bytes()
    for encoding in ("utf-8", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def parse_metadata(dist_info: Path) -> dict:
    """``name``, ``version``, ``label`` and ``license_files`` of a dist-info."""
    meta = dist_info / "METADATA"
    if not meta.exists():
        meta = dist_info / "PKG-INFO"
    name, version, label, files = dist_info.name, "", "", []
    if meta.exists():
        msg = Parser().parsestr(read_text(meta))
        name = msg.get("Name", name) or name
        version = msg.get("Version", "") or ""
        files = [v.strip() for v in msg.get_all("License-File", []) if v.strip()]
        expression = (msg.get("License-Expression") or "").strip()
        field = (msg.get("License") or "").strip()
        classifiers = [c.split("::")[-1].strip()
                       for c in msg.get_all("Classifier", []) if c.startswith("License ::")]
        if expression:
            label = expression
        elif field and "\n" not in field and len(field) <= 64:
            label = field
        elif classifiers:
            label = ", ".join(dict.fromkeys(classifiers))
    if not version and "-" in dist_info.stem:
        version = dist_info.stem.rsplit("-", 1)[-1]
    return {"name": name, "version": version, "label": label, "license_files": files}


def license_text(dist_info: Path, license_files, source_dir: Path | None = None) -> str:
    """All license text of a distribution, or "" when it ships none."""
    seen, chunks = set(), []

    def add(path: Path):
        resolved = path.resolve()
        if resolved in seen or not path.is_file():
            return
        seen.add(resolved)
        text = read_text(path).strip("\n")
        if text.strip():
            chunks.append(text)

    licenses = dist_info / "licenses"
    for rel in license_files:
        rel = rel.lstrip("/\\")
        for base in (dist_info, licenses, *([source_dir] if source_dir else [])):
            if (base / rel).is_file():
                add(base / rel)
                break
    if not chunks:
        for base in (dist_info, licenses):
            if base.is_dir():
                files = base.rglob("*") if base == licenses else base.iterdir()
                for path in sorted(files):
                    if path.is_file() and looks_like_license(path.name):
                        add(path)
    if not chunks and source_dir and source_dir.is_dir():
        for path in sorted(source_dir.iterdir()):
            if path.is_file() and looks_like_license(path.name):
                add(path)
    return "\n\n".join(chunks)


def _family(name: str) -> str | None:
    key = re.split(r"[-_]", name.strip().lower(), maxsplit=1)[0]
    return key if len(key) >= 4 else None


def gather(dist_infos, extras=(), source_dirs=None) -> tuple[list[Component], list[str]]:
    """Components (sorted by name) and those without license text.

    *dist_infos*: ``.dist-info`` directories; *extras*: ``(name, license
    path)`` for what is not a Python distribution; *source_dirs*: dist-info ->
    the checkout it was installed from.
    """
    source_dirs = {str(k): Path(v) for k, v in (source_dirs or {}).items() if v}
    raw, seen = [], set()
    for dist_info in dist_infos:
        dist_info = Path(dist_info)
        if dist_info.name.lower() in seen:
            continue
        seen.add(dist_info.name.lower())
        meta = parse_metadata(dist_info)
        text = license_text(dist_info, meta["license_files"],
                            source_dirs.get(str(dist_info))) or None
        raw.append((meta, text))

    family_text: dict[str, str] = {}
    for meta, text in raw:
        family = _family(meta["name"])
        if text and family:
            family_text.setdefault(family, text)

    components, missing = [], []
    for meta, text in raw:
        if text is None:
            text = family_text.get(_family(meta["name"]) or "")
        if not text:
            spdx = spdx_id(meta["label"])
            if spdx:
                text = (f'[This distribution declares the "{spdx}" license but does not '
                        f"include its text; the standard {spdx} text is reproduced below.]"
                        f"\n\n{SPDX_TEMPLATES[spdx]}")
        if not text:
            missing.append(f"{meta['name']} {meta['version']}".strip())
            continue
        components.append(Component(meta["name"], meta["version"],
                                    meta["label"] or "see license text", text))
    for name, path in extras:
        path = Path(path)
        if not path.is_file():
            missing.append(f"{name} (missing file: {path})")
            continue
        components.append(Component(name, "", "", read_text(path).strip("\n")))
    components.sort(key=lambda c: c.name.lower())
    return components, missing


def render(title: str, components: list[Component]) -> str:
    rule, thin = "=" * 80, "-" * 80
    groups: dict[str, list[str]] = {}
    for c in components:
        display = c.name + (f" {c.version}" if c.version else "") + (f" — {c.label}" if c.label else "")
        groups.setdefault(c.text, []).append(display)

    lines = [rule, "THIRD-PARTY SOFTWARE NOTICES", rule, "",
             f"{title} bundles the third-party components listed below. Each is the",
             "property of its respective copyright holders and is provided under the",
             "license reproduced with it.", "",
             "Generated by tuihost.notices from the components bundled at build time.", "",
             "Bundled components", thin]
    lines += [f"  - {d}" for d in sorted((d for ds in groups.values() for d in ds), key=str.lower)]
    lines.append("")
    for text, displays in groups.items():
        lines.append(rule)
        if len(displays) == 1:
            lines.append(displays[0])
        else:
            lines.append("The following components are provided under the license reproduced below:")
            lines += [f"  - {d}" for d in displays]
        lines += [rule, "", text, ""]
    return "\n".join(lines).rstrip("\n") + "\n"


def write_notices(output, title, dist_infos, extras=(), source_dirs=None,
                  allow_missing=False) -> tuple[list[Component], list[str]]:
    """Write the notices file; raises :class:`NoticesError` when a component
    has no license text, unless *allow_missing* (then it is left out)."""
    components, missing = gather(dist_infos, extras, source_dirs)
    if missing and not allow_missing:
        raise NoticesError(missing)
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(render(title, components), encoding="utf-8")
    return components, missing


def _extra(spec: str) -> tuple[str, Path]:
    name, sep, path = spec.partition("=")
    if not sep or not name.strip() or not path.strip():
        raise argparse.ArgumentTypeError(f"--extra must be NAME=PATH, got {spec!r}")
    return name.strip(), Path(path.strip())


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m tuihost.notices",
                                description=__doc__.split("\n\n")[0])
    p.add_argument("--title", default="This application")
    p.add_argument("--output", required=True)
    p.add_argument("--dist-info", action="append", default=[], metavar="DIR",
                   help="a bundled distribution's .dist-info (repeatable)")
    p.add_argument("--scan", action="append", default=[], metavar="DIR",
                   help="every *.dist-info in DIR (repeatable)")
    p.add_argument("--extra", action="append", default=[], type=_extra, metavar="NAME=PATH",
                   help="non-Python component and its license file (repeatable)")
    p.add_argument("--allow-missing", action="store_true",
                   help="warn instead of failing when a component has no license text")
    args = p.parse_args(argv)
    dist_infos = [*args.dist_info, *(d for s in args.scan for d in sorted(Path(s).glob("*.dist-info")))]
    if not dist_infos and not args.extra:
        p.error("nothing to do: give --dist-info, --scan or --extra")
    try:
        components, missing = write_notices(args.output, args.title, dist_infos, args.extra,
                                            allow_missing=args.allow_missing)
    except NoticesError as e:
        print("error: no license text for:", *(f"  - {m}" for m in e.missing), sep="\n",
              file=sys.stderr)
        return 1
    for m in missing:
        print(f"warning: no license text for {m} (left out)", file=sys.stderr)
    print(f"wrote {args.output} ({len(components)} components)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
