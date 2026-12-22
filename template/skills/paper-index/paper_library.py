"""Move a repo's PDFs to the shared library folder, and find them afterwards.

A repo names its library folders in ``paper_index.toml`` (``library_roots``)
and records each PDF it has moved out in ``papers/library_manifest.jsonl``
(``path``, ``sha256``, ``bytes``). The library is a second ``papers/`` folder:
``papers/robotics/X.pdf`` lives at ``<library>/robotics/X.pdf``; a path outside
``papers/`` keeps its whole relative path. ``count_papers.py`` reads the
manifest for ``check``; this module writes it.

Reached through ``paper_index.py``::

    to-library [--apply] [--match GLOB] [--limit N] [<root>]
    library-verify [<root>]
    locate <slug-or-filename> [<root>]

``to-library`` order, per PDF: read the committed bytes from git, put them in
the first library folder (or confirm the file already there is identical),
write the manifest row, then ``git rm`` the repo copy. A run stopped at any
point is finished by running it again. It never overwrites or deletes a
library file, never removes a repo file whose library copy it has not just
compared, and never commits. Stdlib only, Python 3.9+.
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from count_papers import (
    CONFIG_FILE,
    MANIFEST_FILE,
    _resolve,
    library_dirs,
    library_relpath,
    load_config,
    parse_entries,
    read_manifest,
    sparse_absent_files,
)

SOURCE_RE = re.compile(r"^- \*\*Source:\*\*\s*(.+?)\s*$", re.MULTILINE)
GIT_SYMLINK_MODE = "120000"


def _git(root: Path, *args: str) -> bytes:
    """Paths are passed as they are: a ``?`` or ``[`` in a filename is not a pattern."""
    return subprocess.run(
        ["git", "--literal-pathspecs", "-C", str(root), *args], capture_output=True, check=True
    ).stdout


def _nul_list(raw: bytes) -> list[str]:
    return [p for p in raw.decode("utf-8").split("\0") if p]


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _err(message: str) -> None:
    print(message, file=sys.stderr)


def _replace_with(path: Path, data: bytes) -> None:
    """Write beside ``path``, then rename into place; leave no partial file behind."""
    tmp = path.with_name(path.name + f".part-{os.getpid()}")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


def _write_manifest(root: Path, rows: dict[str, dict]) -> None:
    text = "".join(json.dumps(rows[p], ensure_ascii=False) + "\n" for p in sorted(rows))
    _replace_with(root / MANIFEST_FILE, text.encode("utf-8"))


def _copy_into_library(dest: Path, data: bytes, sha256: str) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    _replace_with(dest, data)
    if _sha256_file(dest) != sha256:
        raise OSError(f"{dest} does not match the committed file after copying")


def _tracked_pdfs(root: Path, pdf_dirs: list[str]) -> tuple[dict[str, str], list[str]]:
    """(path -> git blob id for each tracked PDF file, tracked links named *.pdf)."""
    blobs: dict[str, str] = {}
    links: list[str] = []
    for record in _nul_list(_git(root, "ls-files", "-s", "-z", "--", *pdf_dirs)):
        meta, _, path = record.partition("\t")
        if not path.endswith(".pdf"):
            continue
        mode, blob_id = meta.split()[:2]
        if mode == GIT_SYMLINK_MODE:
            links.append(path)
        else:
            blobs[path] = blob_id
    return blobs, links


def _differs_from_head(root: Path, pdf_dirs: list[str]) -> set[str]:
    """Paths whose working copy or staged copy is not the committed one."""
    changed: set[str] = set()
    for scope in ([], ["--cached"]):
        changed.update(
            _nul_list(
                _git(root, "diff", "--name-only", "-z", "--relative", *scope, "HEAD", "--", *pdf_dirs)
            )
        )
    return changed


def to_library(root: str, apply: bool, match: str | None, limit: int | None) -> int:
    root_path = Path(root)
    cfg = load_config(root_path)
    dirs = library_dirs(cfg)
    if not dirs:
        _err(f"{CONFIG_FILE} sets no library_roots: name the library folder there first.")
        return 2
    lib = dirs[0]
    if not lib.is_dir():
        _err(
            f"The library folder {lib} is not on this machine. Nothing was changed. "
            f"Create it, or wait for it to sync, then run this again."
        )
        return 2
    top = Path(_git(root_path, "rev-parse", "--show-toplevel").decode("utf-8").strip()).resolve()
    if top == lib.resolve() or top in lib.resolve().parents:
        _err(
            f"The library folder {lib} is inside this repo. Nothing was changed. "
            f"A library folder must be outside every repo that uses it."
        )
        return 2
    manifest, issues = read_manifest(root_path)
    if issues:
        for issue in issues:
            _err(issue)
        _err(f"Fix {MANIFEST_FILE} first. Nothing was changed.")
        return 2

    pdf_dirs = ["papers", *cfg.extra_pdf_dirs]
    blobs, links = _tracked_pdfs(root_path, pdf_dirs)
    changed = _differs_from_head(root_path, pdf_dirs)

    def wanted(path: str) -> bool:
        return match is None or fnmatch.fnmatchcase(path, match)

    candidates = sorted(p for p in blobs if wanted(p))
    skipped = [p for p in candidates if p in changed]
    todo = [p for p in candidates if p not in changed]
    if limit is not None:
        todo = todo[:limit]

    done = 0
    total_bytes = 0
    blocked = 0
    planned: dict[Path, str] = {}
    for rel in todo:
        dest = lib / library_relpath(rel)
        if dest.is_symlink() or (dest.exists() and not dest.is_file()):
            blocked += 1
            _err(f"COLLISION {rel}: {dest} exists and is not a regular file. Left both as they are.")
            continue
        already_there = dest.is_file()
        if apply or already_there:
            data = _git(root_path, "cat-file", "blob", f"HEAD:./{rel}")
            sha256 = hashlib.sha256(data).hexdigest()
            size = len(data)
        else:
            size = int(_git(root_path, "cat-file", "-s", f"HEAD:./{rel}"))
        if already_there and _sha256_file(dest) != sha256:
            blocked += 1
            _err(
                f"COLLISION {rel}: {dest} already exists with different contents. "
                f"Left both as they are."
            )
            continue
        if planned.get(dest, blobs[rel]) != blobs[rel]:
            blocked += 1
            _err(
                f"COLLISION {rel}: another PDF in this repo with different contents "
                f"also maps to {dest}."
            )
            continue
        planned[dest] = blobs[rel]
        if apply:
            try:
                if not already_there:
                    _copy_into_library(dest, data, sha256)
                manifest[rel] = {"path": rel, "sha256": sha256, "bytes": size}
                _write_manifest(root_path, manifest)
            except OSError as exc:
                blocked += 1
                _err(f"FAILED {rel}: {exc}. It is still in the repo. Stopped here.")
                break
            _git(root_path, "rm", "--quiet", "--sparse", "--", rel)
        note = " (already in the library)" if already_there else ""
        print(f"{rel} -> {dest} ({size} bytes){note}")
        done += 1
        total_bytes += size

    for rel in skipped:
        _err(
            f"SKIPPED {rel}: it differs from the last commit. Commit or restore it, "
            f"then run this again."
        )
    links = [p for p in links if wanted(p)]
    for rel in links:
        _err(f"SKIPPED {rel}: it is a link, not a PDF file.")

    megabytes = total_bytes / 1e6
    if apply:
        staged = ""
        if (root_path / MANIFEST_FILE).is_file():
            _git(root_path, "add", "--sparse", "--", MANIFEST_FILE)
            staged = f" The removals and {MANIFEST_FILE} are staged; nothing is committed."
        print(f"Moved {done} PDF(s), {total_bytes} bytes ({megabytes:.1f} MB), to {lib}.{staged}")
    else:
        print(
            f"Would move {done} PDF(s), {total_bytes} bytes ({megabytes:.1f} MB), to {lib}. "
            f"Nothing was changed; add --apply to do it."
        )
    return 1 if blocked or skipped or links else 0


def library_verify(root: str) -> int:
    root_path = Path(root)
    cfg = load_config(root_path)
    manifest, issues = read_manifest(root_path)
    for issue in issues:
        _err(issue)
    if not manifest:
        print(f"No rows in {MANIFEST_FILE}: nothing to verify.")
        return 1 if issues else 0
    here = [d for d in library_dirs(cfg) if d.is_dir()]
    if not here:
        _err(
            f"Cannot verify {len(manifest)} PDF(s): no library folder on this machine "
            f"({', '.join(cfg.library_roots) or 'library_roots is not set'})."
        )
        return 1
    bad = 0
    for rel, row in sorted(manifest.items()):
        copies = [c for c in (d / library_relpath(rel) for d in here) if c.is_file()]
        if not copies:
            bad += 1
            _err(f"MISSING {rel}: no {library_relpath(rel)} under {', '.join(map(str, here))}")
        elif not any(_sha256_file(c) == row["sha256"] for c in copies):
            bad += 1
            _err(f"CHANGED {rel}: {copies[0]} does not match the sha256 in the manifest")
    print(f"{len(manifest) - bad} of {len(manifest)} library PDFs match the manifest.")
    return 1 if bad or issues else 0


def locate(root: str, name: str) -> int:
    root_path = Path(root).resolve()
    cfg = load_config(root_path)
    entries, _ = parse_entries((root_path / "PAPER_SUMMARIES.md").read_text(encoding="utf-8"))
    manifest, _ = read_manifest(root_path)
    sparse = sparse_absent_files(root_path)
    elsewhere = sparse | set(manifest)

    cited_by: dict[str, list] = {}
    for entry in entries:
        for ref in entry.pdf_refs:
            found = _resolve(root_path, ref, cfg.extra_pdf_dirs, elsewhere)
            if found is not None:
                cited_by.setdefault(found.relative_to(root_path).as_posix(), []).append(entry)

    matches = sorted(
        rel for rel, citing in cited_by.items() if any(e.slug == name for e in citing)
    )
    if not matches:
        on_disk = {
            p.relative_to(root_path).as_posix()
            for d in ["papers", *cfg.extra_pdf_dirs]
            for p in (root_path / d).rglob("*.pdf")
        }
        known = on_disk | set(cited_by) | set(manifest) | {p for p in sparse if p.endswith(".pdf")}
        matches = sorted(rel for rel in known if rel == name or rel.endswith("/" + name))
    if not matches:
        _err(
            f"No paper matches {name!r}. Give an entry's slug (its ### heading), "
            f"a PDF filename, or the PDF's path."
        )
        return 1

    here = [d for d in library_dirs(cfg) if d.is_dir()]
    failed = False
    for rel in matches:
        in_repo = root_path / rel
        copies = [c for c in (d / library_relpath(rel) for d in here) if c.is_file()]
        if in_repo.is_file():
            print(in_repo)
        elif rel in manifest and copies:
            print(copies[0])
        elif rel in manifest and not here:
            sources = [m.group(1) for e in cited_by.get(rel, []) if (m := SOURCE_RE.search(e.body))]
            _err(
                f"{rel} is in the shared library, and no library folder is on this machine "
                f"({', '.join(cfg.library_roots)}). "
                + (f"Source: {sources[0]}" if sources else "Its entry has no Source: line.")
            )
            failed = True
        elif rel in manifest:
            _err(
                f"{rel} is on the manifest but not in the library "
                f"({', '.join(map(str, here))}). Run library-verify."
            )
            failed = True
        else:
            _err(
                f"{rel} is tracked by git, but this sparse checkout left it out. "
                f"Read it in the repo's main worktree, or write it out with "
                f"`git show 'HEAD:{rel}' > <file>`."
            )
            failed = True
    return 1 if failed else 0
