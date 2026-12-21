#!/usr/bin/env python3
"""repair_text — fix control bytes pdftotext leaves in papers/text extractions.

pdftotext sometimes copies a font's raw character codes instead of Unicode.
A NUL among them makes grep treat the file as binary and print nothing. What
the bytes mean depends on the font, so look before choosing a mode:

    python3 repair_text.py survey FILE...                     NUL count + contexts
    python3 repair_text.py fix --mode MODE [--apply] FILE...  dry run unless --apply

Modes:
    cmex     TeX cmex10 big delimiters: 0x00/0x01, 0x10/0x11 ... -> ( ) [ ]
             (math display equations; opens and closes come in balanced pairs)
    minus    cmsy10 code 0 is the minus sign: 1\\x00a -> 1−a
    t1       T1-encoded text font: ff fi fl ffi ffl ligatures (0x1B-0x1F) and
             dashes, plus cmex; 0x15 is ] when it closes an open 0x14, else –
    glyph29  chart labels stored as \\x00<glyph id>: char = id + 29
             ("\\x00O\\x00D\\x00Q\\x00J" -> "lang")

Any control byte the mode leaves (other than tab, LF, CR, FF) becomes U+FFFD.
A font outside these modes needs its own map; write it by hand from the survey.
Stdlib only.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

KEEP = {0x09, 0x0A, 0x0C, 0x0D}
CMEX = {0x00: "(", 0x01: ")", 0x02: "[", 0x03: "]", 0x10: "(", 0x11: ")",
        0x12: "(", 0x13: ")", 0x14: "[", 0x15: "]", 0x20: "(", 0x21: ")",
        0x22: "[", 0x23: "]"}
T1 = {0x1B: "ff", 0x1C: "fi", 0x1D: "fl", 0x1E: "ffi", 0x1F: "ffl", 0x16: "—"}
GLYPH_RUN = re.compile(r"(?:\x00[^\n])+")


def _is_ctrl(c: str) -> bool:
    return ord(c) < 32 and ord(c) not in KEEP


def _map(text: str, table: dict[int, str]) -> str:
    return "".join(table.get(ord(c), c) if _is_ctrl(c) else c for c in text)


def _t1_brackets_and_dashes(text: str) -> str:
    out, depth = [], 0
    for c in text:
        if c == "\x14":
            depth += 1
            out.append("[")
        elif c == "\x15":
            out.append("]" if depth else "–")
            depth = max(depth - 1, 0)
        else:
            out.append(c)
    return "".join(out)


def _decode_glyph29(m: re.Match) -> str:
    s = m.group(0)
    return "".join(chr(ord(s[i + 1]) + 29) for i in range(0, len(s), 2))


MODES = {
    "cmex": lambda t: _map(t, CMEX),
    "minus": lambda t: _map(t, {0x00: "−"}),
    "t1": lambda t: _map(_t1_brackets_and_dashes(t), {**CMEX, **T1}),
    "glyph29": lambda t: _map(GLYPH_RUN.sub(_decode_glyph29, t), CMEX),
}


def repair(text: str, mode: str) -> str:
    out = MODES[mode](text)
    return "".join("\ufffd" if _is_ctrl(c) else c for c in out)


def cmd_survey(paths: list[Path], contexts: int = 5) -> int:
    for p in paths:
        text = p.read_bytes().decode("utf-8")
        codes = sorted({ord(c) for c in text if _is_ctrl(c)})
        print(f"{p.name}: NUL {text.count(chr(0))}; control codes {[hex(c) for c in codes]}")
        hits = [i for i, c in enumerate(text) if _is_ctrl(c)][:contexts]
        for i in hits:
            print(f"    {text[max(0, i - 40):i + 40]!r}")
    return 0


def cmd_fix(paths: list[Path], mode: str, apply: bool) -> int:
    for p in paths:
        before = p.read_bytes().decode("utf-8")
        after = repair(before, mode)
        print(
            f"{p.name} [{mode}]: NUL {before.count(chr(0))} -> 0, "
            f"unmapped -> U+FFFD {after.count(chr(0xFFFD)) - before.count(chr(0xFFFD))}"
            + ("" if apply else " (dry run)")
        )
        if apply and after != before:
            p.write_bytes(after.encode("utf-8"))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="repair_text.py", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="command", required=True)
    p = sub.add_parser("survey", help="NUL count and contexts of control bytes")
    p.add_argument("files", nargs="+", type=Path)
    p = sub.add_parser("fix", help="map control bytes by font mode")
    p.add_argument("--mode", required=True, choices=sorted(MODES))
    p.add_argument("--apply", action="store_true", help="rewrite the files")
    p.add_argument("files", nargs="+", type=Path)
    args = ap.parse_args(argv)
    if args.command == "survey":
        return cmd_survey(args.files)
    return cmd_fix(args.files, args.mode, args.apply)


if __name__ == "__main__":
    sys.exit(main())
