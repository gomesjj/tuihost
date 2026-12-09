"""What a hosted app ships, and whether the build venv may ship it.

    python -m tuihost.deps --package my_tui [--exclude-import PIL ...]

Run with the *build* interpreter (``tuihost.build`` does this itself); prints a
JSON report on stdout:

- ``first_party``: the app's own distributions (from ``--package``) and
  tuihost; built from source, so neither checked nor listed in the notices.
- ``third_party``: the runtime dependency closure of those, resolved from the
  installed metadata with environment markers evaluated for this machine and
  each entry's ``.dist-info`` directory (read by :mod:`tuihost.notices`).
  Distributions whose every top-level module is excluded from the build
  (``--exclude-import``, from ``tuihost.build.NOFOLLOW``) are left out.
- ``problems``: why this venv must not be bundled; ``tuihost.build`` stops on
  any. A third-party distribution installed editable, from a local path or a
  VCS URL (PEP 610 ``direct_url.json``) may be a build no one released (a
  PuiKit checkout with uncommitted edits); name the ones to let through in
  ``TUIHOST_ALLOW_LOCAL`` (comma-separated, e.g. ``puikit``). Every
  distribution's version must also satisfy each requirement on it: a venv
  left at puikit 1.37 under tuihost's ``puikit>=1.36,<1.37`` is refused.
- ``warnings``, ``python_license`` and ``puikit_dir`` for the notices.

The closure walk and the provenance checks are adapted from XeFM's
``tools/collect_dependencies.py`` (MIT License, Copyright (c) 2026 craftware).
"""

from __future__ import annotations

import argparse
import importlib.metadata as md
import json
import os
import re
import sys
import sysconfig

ALLOW_LOCAL_ENV = "TUIHOST_ALLOW_LOCAL"

#: tuihost's own runtime requirements (pyproject ``dependencies``), used when
#: tuihost is not installed in the build venv (only on ``PYTHONPATH``).
HOST_REQUIREMENTS = ("puikit>=1.36,<1.37",)

#: Packaging tooling: never shipped, even when something declares it.
_SKIP = {"pip", "setuptools", "wheel", "distribute", "pkg-resources"}


def canonical(name: str) -> str:
    """PEP 503 normalised distribution name."""
    return re.sub(r"[-_.]+", "-", name).strip().lower()


def _packaging():
    try:
        from packaging.requirements import Requirement
        from packaging.version import Version
    except ImportError:
        try:
            from pip._vendor.packaging.requirements import Requirement
            from pip._vendor.packaging.version import Version
        except ImportError:
            return None, None
    return Requirement, Version


def parse_requirement(text: str):
    """``(canonical name, extras, marker or None)``; the marker is a
    ``packaging`` Marker, or None when ``packaging`` is unavailable."""
    Requirement, _ = _packaging()
    if Requirement is not None:
        try:
            req = Requirement(text)
            return canonical(req.name), {canonical(e) for e in req.extras}, req.marker
        except Exception:
            pass
    spec = text.partition(";")[0]
    name = re.split(r"[<>=!~;\[\( ]", spec.strip(), maxsplit=1)[0]
    match = re.search(r"\[([^\]]*)\]", spec)
    extras = {canonical(e) for e in match.group(1).split(",") if e.strip()} if match else set()
    # Without packaging the marker can't be evaluated: skip extra-only
    # requirements, keep the rest.
    marker = "extra" if ";" in text and "extra" in text.partition(";")[2] else None
    return canonical(name), extras, marker


def marker_applies(marker, extras=()) -> bool:
    if marker is None:
        return True
    if marker == "extra":
        return bool(extras)
    try:
        if extras:
            return any(marker.evaluate({"extra": e}) for e in extras)
        # Older packaging (pip's vendored copy) has no default for "extra".
        return bool(marker.evaluate({"extra": ""}))
    except Exception:
        return True


def resolve_closure(seeds, excluded=frozenset()):
    """Runtime closure of *seeds* (distribution names or requirement strings).

    Returns ``(resolved, wanted, missing, dropped)``: canonical name ->
    Distribution; canonical name -> ``[(required_by, requirement)]`` for every
    requirement that applies here; names required but not installed; names in
    *excluded* that were required (neither included nor followed).
    """
    resolved: dict[str, md.Distribution] = {}
    expanded: dict[str, set[str]] = {}
    wanted: dict[str, list[tuple[str, str]]] = {}
    missing: list[str] = []
    dropped: set[str] = set()
    queue = []
    for seed in seeds:
        name, extras, _ = parse_requirement(seed)
        queue.append((name, extras, seed if seed != name else None, "tuihost.build"))

    while queue:
        name, extras, req, required_by = queue.pop(0)
        if name in _SKIP:
            continue
        if name in excluded:
            dropped.add(name)
            continue
        if req:
            wanted.setdefault(name, []).append((required_by, req))
        if name in resolved:
            extras = extras - expanded[name]
            if not extras:
                continue
            dist = resolved[name]
        else:
            try:
                dist = md.distribution(name)
            except md.PackageNotFoundError:
                if name not in missing:
                    missing.append(name)
                continue
            resolved[name] = dist
            expanded[name] = set()
        expanded[name] |= extras
        for text in dist.requires or []:
            dep, dep_extras, marker = parse_requirement(text)
            if marker_applies(marker) or (extras and marker_applies(marker, extras)):
                queue.append((dep, dep_extras, text, dist.metadata["Name"]))
    return resolved, wanted, missing, dropped


def direct_url(dist) -> dict | None:
    try:
        raw = dist.read_text("direct_url.json")
        return json.loads(raw) if raw else None
    except Exception:
        return None


def local_source(dist) -> str | None:
    """Where *dist* came from when that was not a package index, else None."""
    info = direct_url(dist)
    if not info:
        return None
    url = info.get("url", "?")
    if (info.get("dir_info") or {}).get("editable"):
        return f"editable from {url}"
    if "vcs_info" in info:
        return f"{info['vcs_info'].get('vcs', 'VCS')} {url}"
    return url


def is_editable(dist) -> bool:
    return bool(((direct_url(dist) or {}).get("dir_info") or {}).get("editable"))


def source_dir(dist) -> str | None:
    """The local directory a distribution was installed from, if any (its
    checkout holds the LICENSE an editable install's metadata may lack)."""
    url = (direct_url(dist) or {}).get("url", "")
    if url.startswith("file://"):
        from urllib.parse import unquote, urlparse
        path = unquote(urlparse(url).path)
        if os.name == "nt" and re.match(r"^/[A-Za-z]:", path):
            path = path[1:]
        return path if os.path.isdir(path) else None
    return None


def allowed_local() -> set[str]:
    raw = os.environ.get(ALLOW_LOCAL_ENV, "")
    return {canonical(n) for n in raw.split(",") if n.strip()}


def version_problems(resolved, wanted, skip=()) -> list[str]:
    Requirement, Version = _packaging()
    if Requirement is None:
        return []
    problems = []
    for name, reqs in sorted(wanted.items()):
        if name not in resolved or name in skip:
            continue
        dist = resolved[name]
        try:
            version = Version(dist.version)
        except Exception:
            continue
        for required_by, text in reqs:
            try:
                req = Requirement(text)
            except Exception:
                continue
            if req.specifier and not req.specifier.contains(version, prereleases=True):
                problems.append(f"{dist.metadata['Name']} {dist.version} does not satisfy "
                                f"{req.name}{req.specifier} (from {required_by})")
    return problems


def dist_info_dir(dist) -> str | None:
    path = getattr(dist, "_path", None)
    return str(path) if path is not None else None


def import_names_to_dists() -> dict[str, list[str]]:
    try:
        mapping = md.packages_distributions()
    except Exception:
        return {}
    # Editable installs can list the same distribution more than once.
    return {mod: list(dict.fromkeys(canonical(d) for d in dists))
            for mod, dists in mapping.items()}


def excluded_dists(exclude_imports, mapping) -> set[str]:
    """Distributions whose every top-level module is in *exclude_imports*."""
    tops: dict[str, set[str]] = {}
    for mod, dists in mapping.items():
        for d in dists:
            tops.setdefault(d, set()).add(mod)
    excluded = set(exclude_imports)
    return {d for d, mods in tops.items()
            if (public := {m for m in mods if not m.startswith("_")}) and public <= excluded}


def python_license() -> str | None:
    paths = sysconfig.get_paths()
    dirs = [paths.get("stdlib"), paths.get("platstdlib")]
    dirs += [os.path.dirname(d) for d in dirs[:1] if d]  # Windows: <install>\\LICENSE.txt
    dirs += [sys.base_prefix, getattr(sys, "base_exec_prefix", None), sys.prefix]
    for d in dirs:
        if not d:
            continue
        for name in ("LICENSE.txt", "LICENSE"):
            path = os.path.join(d, name)
            if os.path.isfile(path):
                return path
    return None


def puikit_dir() -> str | None:
    import importlib.util
    spec = importlib.util.find_spec("puikit")
    return os.path.dirname(spec.origin) if spec and spec.origin else None


def report(packages, exclude_imports=()) -> dict:
    mapping = import_names_to_dists()
    problems: list[str] = []
    warnings: list[str] = []

    app_dists: list[str] = []
    for pkg in packages:
        dists = mapping.get(pkg.split(".")[0], [])
        if not dists:
            problems.append(f"package {pkg!r} is not installed in this venv, so its "
                            "dependencies are unknown: pip install the app (pip install -e .)")
        app_dists += [d for d in dists if d not in app_dists]
    try:
        md.distribution("tuihost")
        host_seeds = ["tuihost"]
    except md.PackageNotFoundError:
        host_seeds = list(HOST_REQUIREMENTS)
        warnings.append("tuihost is not installed in this venv; using its built-in "
                        f"requirements {', '.join(HOST_REQUIREMENTS)}")
    first_party = app_dists + [d for d in ("tuihost",) if d not in app_dists]

    excluded = excluded_dists(exclude_imports, mapping) - set(first_party)
    resolved, wanted, missing, dropped = resolve_closure(app_dists + host_seeds, excluded)
    for name in missing:
        problems.append(f"{name} is required but not installed")

    third = {n: d for n, d in resolved.items() if n not in first_party}
    allowed = allowed_local()
    stale = set()
    for name, dist in sorted(third.items()):
        src = local_source(dist)
        if not src:
            continue
        if name in allowed:
            warnings.append(f"{dist.metadata['Name']} is not from a package index ({src}); "
                            f"bundled anyway, as {ALLOW_LOCAL_ENV} names it")
            if is_editable(dist):
                # Its metadata keeps the version current at `pip install -e` time.
                stale.add(name)
        else:
            problems.append(
                f"{dist.metadata['Name']} {dist.version} is not from a package index ({src}), "
                "so the app could ship a build no one released: install the released "
                f"version (pip install --force-reinstall --no-deps {dist.metadata['Name']}), "
                f"or for a development build set {ALLOW_LOCAL_ENV}={name}")
    problems += version_problems(resolved, wanted, skip=stale | set(first_party))
    if _packaging()[0] is None:
        warnings.append("packaging is not available: versions not checked")

    return {
        "first_party": first_party,
        "third_party": [
            {"name": d.metadata["Name"], "version": d.version, "dist_info": dist_info_dir(d),
             "source_dir": source_dir(d)}
            for _, d in sorted(third.items())
        ],
        "excluded": sorted(dropped),
        "problems": problems,
        "warnings": warnings,
        "python_license": python_license(),
        "python_version": sys.version.split()[0],
        "puikit_dir": puikit_dir(),
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m tuihost.deps", description=__doc__.split("\n\n")[0])
    p.add_argument("--package", action="append", default=[],
                   help="the app's import package (repeatable)")
    p.add_argument("--exclude-import", action="append", default=[],
                   help="top-level module left out of the build (repeatable)")
    args = p.parse_args(argv)
    json.dump(report(args.package, args.exclude_import), sys.stdout, indent=2)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
