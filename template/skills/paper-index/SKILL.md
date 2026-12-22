---
name: paper-index
description: Use when a paper-collection repo's PAPER_INDEX.md or PAPER_RELATED.md needs regenerating or checking against PAPER_SUMMARIES.md, when adding the pre-commit hook to such a repo, or when you need to find a paper's PDF or move a repo's PDFs to the shared library folder. Bundles the stdlib-only paper_index.py tool (index, check, counts, locate, to-library, library-verify).
---

`{{skills_dir}}` is `~/.claude/skills` on Claude Code and `/home/claude/.claude_researcher_template/template/skills` in the claude.ai sandbox.
Sandbox-specific notes (REST for Issues/Pulls, the post-commit push hook) are in RESEARCHER.md.

<required>
CRITICAL: Add the following steps to your task list:

1. After editing any PAPER_SUMMARIES.md entry, run `index` — never hand-edit a generated block
2. Before committing, run `check`; fix what it reports in the entry, then `index` again
3. Stage PAPER_SUMMARIES.md, PAPER_INDEX.md and PAPER_RELATED.md together
</required>

Announce at start: "I'm using the paper-index skill to regenerate/check the index."

PAPER_SUMMARIES.md is the source of truth: one `### <slug>` entry per paper carrying the metadata bullets below. Everything else is derived from it by the tool — PAPER_INDEX.md's marker-scoped blocks (counts, Quick Reference table, section list), PAPER_RELATED.md (the reverse index of `Related`), and PAPER_SUMMARIES.md's own header count line. Edit entries, not rows.

## Commands

```
python3 {{skills_dir}}/paper-index/paper_index.py index .              # rewrite the generated files
python3 {{skills_dir}}/paper-index/paper_index.py check .              # exit 1 if stale or inconsistent (strict)
python3 {{skills_dir}}/paper-index/paper_index.py check --no-strict .  # missing Focus/One-liner only warns
python3 {{skills_dir}}/paper-index/paper_index.py counts .             # counts + problems, no exit code
python3 {{skills_dir}}/paper-index/paper_index.py locate <slug> .      # where a paper's PDF is on this machine
python3 {{skills_dir}}/paper-index/paper_index.py to-library .         # plan a move of tracked PDFs to the library; --apply does it
python3 {{skills_dir}}/paper-index/paper_index.py library-verify .     # re-hash the library PDFs on the manifest
```

The python form is the only form — there is no Makefile (dropped 2026-09-17; `make` is absent on the web sandbox anyway). Stdlib only, Python 3.9+ — whatever `python3` is on PATH.

`check` runs two checks and exits with the first non-zero: the generated files must equal a fresh render (strict: every entry has Focus + One-liner and a derivable Paper label, no `Related` slug dangles, no One-liner over 60 words), then the counts must reconcile (every File/Text ref resolves, no unreferenced PDF under `papers/`, every top-level `papers/*.pdf` has a `papers/text/` extraction, no file under `papers/text/` contains a NUL byte, the header claims match).

A file counts as present if it is on disk, a sparse checkout left it out (git's skip-worktree bit), or the library manifest lists it (next section), so a worktree made with `git sparse-checkout set --no-cone '/*' '!*.pdf'` gives the same counts as a full checkout. A tracked file deleted by hand is still missing. In such a worktree a new PDF needs `git add --sparse`.

Inside a commit (the pre-commit hook; git sets `GIT_INDEX_FILE`), `check` also fails with `unstaged_file_refs` when a `File:` ref that HEAD does not already have points at a PDF that is on disk but not in the commit: stage it, or list it in `.gitignore` if the repo keeps its PDFs out of git. Run by hand, `check` does not apply this, because a paper is checked before it is staged.

## PDFs kept in a shared library

A repo can keep its PDFs in a folder outside git. It names the folder or folders in `paper_index.toml` (`library_roots`) and tracks one row per moved PDF in `papers/library_manifest.jsonl` (`path`, `sha256`, `bytes`). The library is a second `papers/`: `papers/robotics/X.pdf` is at `<library>/robotics/X.pdf`, and a path outside `papers/` keeps its whole relative path (`blogs/a/Y.pdf` is at `<library>/blogs/a/Y.pdf`). `File:` bullets do not change.

- **To open a PDF, run `locate`** with the entry's slug, the filename, or the path. It prints the repo copy if there is one, else the library copy. It exits 1 when the PDF is in neither place on this machine (no library folder here, as in the claude.ai sandbox, or a sparse checkout left it out) and prints the entry's `Source:` link; work from `papers/text/` or fetch the source.
- `check` counts a manifest path as present. Where a library folder exists on the machine, every manifest row must have its file there at the recorded size, else `library_files_missing`. Where none exists, `check` passes and prints how many PDFs it took on the manifest's word. `library_manifest_issues` covers a malformed or repeated row, a path that is also still in the repo, and a manifest in a repo that sets no `library_roots`.
- `to-library` moves tracked PDFs (under `papers/` and the `extra_pdf_dirs` roots, `exempt_dirs` included) into the first library folder. It is a dry run unless `--apply`; `--match GLOB` and `--limit N` narrow it. It stages the removals and the manifest and does not commit; commit them with `paper_index.toml`. Exit 1 means a collision (the library already has a different file at that path, to be settled by hand) or a PDF that differs from the last commit (commit or restore it); the rest of the run still happens. Running it again finishes an interrupted run. It never overwrites or deletes a library file.
- `library-verify` re-hashes every library file on the manifest. Run it after a move and whenever a library file is in doubt; `check` compares sizes only.
- Adding a paper is unchanged: the PDF lands in the repo's `papers/`, and a later `to-library --apply` moves it.

## Repairing extracted text

pdftotext sometimes copies a font's raw character codes instead of Unicode. A NUL among them makes `grep` treat the file as binary and print nothing, so the extraction is silently unsearchable; `check` reports it as `text_files_with_nul`. What the bytes mean depends on the font, so look first, then pick a mode:

```
python3 {{skills_dir}}/paper-index/repair_text.py survey papers/text/<file>.txt
python3 {{skills_dir}}/paper-index/repair_text.py fix --mode <mode> papers/text/<file>.txt          # dry run
python3 {{skills_dir}}/paper-index/repair_text.py fix --mode <mode> --apply papers/text/<file>.txt
```

Modes: `cmex` (big math brackets, balanced 0x00/0x01-style pairs inside equations), `minus` (0x00 is a minus sign: `1\x00a`), `t1` (ligatures — `de\x1cned` — and dashes, plus brackets), `glyph29` (chart labels as `\x00<code>` runs that read as text after adding 29). Bytes a mode leaves become U+FFFD. A font outside these modes needs a hand-written map; the survey's contexts are the evidence for it.

## Tool locator

The hook finds the tool in this order: `$PAPER_INDEX_DIR`, then `/home/claude/.claude_researcher_template/template/skills/paper-index` (web clone), then `$HOME/.claude/skills/paper-index` (Claude Code). The hook skips with a message when none exists — a collaborator without the skill can still commit.

## The metadata contract

An entry is `### <slug>` (kebab-case, stable once merged), then `**Title:** <title> (<authors>, <year> — <org>)`, then the bullets:

```
- **Authors:** ...
- **Date:** ...
- **File:** `<name>.pdf`            # or **Files:** + indented sub-bullets; or **Text extraction:** `papers/text/<name>.md` for web captures
- **Source:** ...
- **Focus:** 2-5 words
- **One-liner:** ≤50-word thesis with the number that carries it, if any (warn >50, fail >60)
- **Related:** `slug-a`, `slug-b`   # only slugs that exist in this repo
- **Index label:** Surname (Org) (Year)   # ONLY when the Title parenthetical does not parse
- **Summarized:** YYYY-MM-DD
```

Rules the tool enforces (from `gen_index.py`):
- Row order is section order, then entry order, as in PAPER_SUMMARIES.md.
- Key Contribution = One-liner. Paper = Index label, else derived from the Title parenthetical `(<authors> — <org>, <year>)` or `(<authors>, <year> — <org>)` → `<authors> (<org>) (<year>)`, `(<authors>, <year>)` → `<authors> (<year>)`, where `<year>` is a plain 4-digit year (optionally `2024a` or `2024/2025`) and `<org>` is copied verbatim; anything else does not parse and is reported. File = first file (+N for multi-part), the text path for text-only entries, `—` for reference-only.
- Entries missing Focus or One-liner are reported and omitted (warning; error under strict). A `Related` slug naming no entry is always an error. A `###` above the first `##` is an error.
- An entry is local (a File ref resolves to a PDF), text-only (only a text ref resolves), reference-only (the block says `reference-only`), else unclassified — which fails.

The body is free-form; keep a `Key findings:` paragraph with a number (empirical papers) and a `Relevance:` paragraph — the `condense-summary` skill's checker reads those.

## Per-repo config — `paper_index.toml` (optional)

```toml
[paths]
extra_pdf_dirs = ["blogs", "gladstone"]     # refs also resolve under these roots
exempt_dirs = ["papers/org_docs"]           # PDFs catalogued elsewhere; skipped by the unreferenced sweep
pending_index = "papers/pending_index.txt"  # PDFs awaiting summaries; stale lines fail
library_roots = ["~/data/paper-library/pdfs"]  # folders holding PDFs moved out of the repo; ~ is expanded per machine
```

## Setting up a repo

1. Markers. PAPER_INDEX.md needs three pairs, PAPER_SUMMARIES.md one; each `<!-- BEGIN GENERATED: <name> -->` … `<!-- END GENERATED: <name> -->` on its own lines, exactly once. Names: `counts`, `quick-reference`, `section-list` (INDEX); `summaries-header` (SUMMARIES). The tool never invents markers — a file without them is left alone.
2. Hook: `mkdir -p .githooks && python3 {{skills_dir}}/paper-index/paper_index.py --print-hook > .githooks/pre-commit && chmod +x .githooks/pre-commit && git config core.hooksPath .githooks`. The hook is tracked; `core.hooksPath` is per-clone, so every fresh clone (web sessions included) runs the `git config` line once. It is check-only: it refuses a commit whose staged PAPER_SUMMARIES.md disagrees with the generated files, and a commit whose regenerated files are fresh on disk but unstaged. It runs the check only when the commit stages PAPER_SUMMARIES/INDEX/RELATED, `paper_index.toml`, `papers/library_manifest.jsonl`, or a PDF under `papers/` or an `extra_pdf_dirs` root (read at commit time), so a report PDF elsewhere doesn't trigger it. A hook installed before 2026-11-04 fires on any PDF; re-run this step to update it.
3. `index`, then `check`; commit the three files together.

`init-paper-collection` does 1–3 for a new repo.

## Condense fan-out (many entries at once)

```
python3 {{skills_dir}}/paper-index/fanout_make_prompts.py shards.json . --out-dir /tmp/condense-prompts --frag-dir /tmp/condense-frag
python3 {{skills_dir}}/paper-index/fanout_apply.py . --frag /tmp/condense-frag            # dry run; add --apply to write
python3 {{skills_dir}}/paper-index/fanout_verify.py . /tmp/condense-frag
```

`shards.json` is `{shard: {"section": ..., "keys": [slugs]}}`, ≤10 slugs per shard. Launch one subagent per prompt file, all in one message; agents write fragments and never touch tracked files. After each wave: apply, verify, `index`, `check`, commit with the slugs in the subject.
