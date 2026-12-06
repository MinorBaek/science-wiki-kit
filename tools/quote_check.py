#!/usr/bin/env python3
"""Check the verbatim quotes of an evidence table against the source, and their page.

Usage:
    python -I tools/quote_check.py <evidence.md> <source.pdf|source.txt>
    python -I tools/quote_check.py --self-test

evidence.md holds a markdown table (step 5b of wiki-ingest or of the synthesis workflow). The
quote column is the one whose header contains "quote"; the page column, the one whose header
contains "page". A quote may hold several exact pieces joined by " ... " or "…". A piece that
starts with IMAGE: is listed as LOOK: it must be read on the rendered page, never passed here.

The source is a PDF (read with `pdftotext -enc UTF-8`, with and without -layout, page by page),
or a text file split into pages by form feeds or by lines "===== PDF pN / printed pM =====".

One line per piece:
    OK      found on the page the row claims (or the row claims no page)
    PAGE    found, but on another page than the row claims
    OK~     found only after dropping everything but letters and digits: look at it
    SIGN    found only that way, and a sign or comparator differs from the source (< > = ±, a minus
            before a number): "p > 0.05" against "p < 0.05". Look at the rendered page
    MISS    not found. Usually the tool (two columns, a table, a scanned page): look at it
    SHORT   a piece of one or two letters or digits: too short to prove anything, quote more
    EMPTY   a row whose quote cell is empty or has no piece at all
    NOQUOTE the file has no table with a quote column, so nothing was checked
    LOOK    an IMAGE: piece
A piece found on more than one page gets "(also on ...)": check that the row cites the right one.
A piece found twice on the same page gets "(twice on p. N)": say which one the row means.
A number in the row's finding column (header with "finding", "claim" or "hallazgo") that its quote
cell does not contain gets a NUM line: a warning, not a failure (rounding and units give false ones).

Every run also searches a control phrase that must not be found; if it is found, the matcher is
broken and the run stops with exit 2. Exit 1 if any piece is MISS, PAGE, SIGN, SHORT, EMPTY or
NOQUOTE, else 0.

A pass is not a proof: it says the words are in the source, not that they support the finding.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
import unicodedata
from pathlib import Path

CONTROL = "the quick brown fox jumps over seventeen lazy dogs in quote check"
MARK = re.compile(r"^=+ PDF p(\d+)(?: / printed p\S+)? =+\s*$", re.M)
QUOTES = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"',
                        "‐": "-", "‑": "-", "–": "-", "—": "-", "−": "-",
                        " ": " "})


def norm(s: str) -> str:
    """Fold ligatures (NFKC), quotes and dashes, line-break hyphens and whitespace; lower case."""
    s = unicodedata.normalize("NFKC", s).translate(QUOTES)
    s = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", s)
    return re.sub(r"\s+", " ", s).strip().lower()


def alnum(s: str) -> str:
    # Some journal fonts extract "=" as "¼" and "±" as "6": drop vulgar fractions before NFKC
    # would turn them into digits (Padua 2015, J Athl Train).
    return re.sub(r"[^0-9a-z]+", "", norm(re.sub("[¼½¾]", "", s)))


def split_pages(text: str) -> list[tuple[int, str]]:
    """Pages as (number, text), numbered from 1. Markers first, then form feeds."""
    if MARK.search(text):
        parts = MARK.split(text)
        return [(int(parts[i]), parts[i + 1]) for i in range(1, len(parts) - 1, 2)]
    if "\f" in text:
        return [(i, t) for i, t in enumerate(text.split("\f"), 1) if t.strip() or i == 1]
    return [(0, text)]  # one block: page unknown


def read_source(path: Path) -> list[list[tuple[int, str]]]:
    """One or two page lists (plain and -layout for a PDF)."""
    if path.suffix.lower() != ".pdf":
        return [split_pages(path.read_text(encoding="utf-8", errors="replace"))]
    exe = shutil.which("pdftotext")
    if not exe:
        sys.exit("pdftotext not found: install poppler, or pass a .txt extraction")
    out = []
    for extra in ([], ["-layout"]):
        txt = subprocess.run([exe, "-enc", "UTF-8", *extra, str(path), "-"], capture_output=True,
                             check=True).stdout.decode("utf-8", errors="replace")
        out.append(split_pages(txt))
    return out


def locate(piece: str, layouts: list[list[tuple[int, str]]]) -> tuple[str, list[int]]:
    """('exact' | 'alnum' | '', pages). Also tries each pair of consecutive pages joined."""
    for kind, fold in (("exact", norm), ("alnum", alnum)):
        q = fold(piece)
        if not q:
            return "", []
        hits: set[int] = set()
        for pages in layouts:
            folded = [(n, fold(t)) for n, t in pages]
            hits.update(n for n, t in folded if q in t)
            if not hits:
                sep = "" if kind == "alnum" else " "
                for (n1, t1), (_, t2) in zip(folded, folded[1:]):
                    if q in t1 + sep + t2:
                        hits.add(n1)
        if hits:
            return kind, sorted(hits)
    return "", []


def claimed_pages(cell: str) -> set[int]:
    """PDF pages a row claims. In each ';'-separated group, the numbers before the first '/'
    (the PDF side of 'PDF / printed'), ranges expanded; without '/', the first number.
    '1/589; 4/592' -> {1, 4}; 'PDF 112, 113 / pp. 99, 100' -> {112, 113}; 'PDF 6-8' -> {6, 7, 8}."""
    out: set[int] = set()
    for group in cell.split(";"):
        pdf_side = group.split("/")[0] if "/" in group else group
        spans = re.findall(r"(\d+)\s*[-–]\s*(\d+)|(\d+)", pdf_side)
        if "/" not in group:
            spans = spans[:1]
        for a, b, single in spans:
            if single:
                out.add(int(single))
            elif int(b) >= int(a) and int(b) - int(a) < 200:
                out.update(range(int(a), int(b) + 1))
    return out


def table_rows(md: str) -> list[tuple[str, str, str, str]]:
    """(row label, quote cell, page cell, finding cell) for each data row of every table with a
    quote column. The finding cell is '' when the table has no finding column."""
    rows, qi, pi, fi, n = [], None, None, None, 0
    for line in md.splitlines():
        if not line.lstrip().startswith("|"):
            qi = None
            continue
        cells = [c.strip() for c in re.split(r"(?<!\\)\|", line.strip().strip("|"))]
        low = [c.lower() for c in cells]
        if qi is None:
            qs = [i for i, c in enumerate(low) if "quote" in c or "cita" in c]
            if qs:
                qi = qs[0]
                ps = [i for i, c in enumerate(low) if "page" in c or "pág" in c or "pag" in c]
                pi = ps[0] if ps else None
                fs = [i for i, c in enumerate(low) if i != qi and ("finding" in c or "claim" in c or "hallazgo" in c)]
                fi = fs[0] if fs else None
            continue
        if set("".join(cells)) <= set("-: "):
            continue
        n += 1

        def cell(i):
            return cells[i] if i is not None and i < len(cells) else ""
        rows.append((str(n), cell(qi), cell(pi), cell(fi)))
    return rows


SIGNS = re.compile(r"[<>≤≥=±]|(?<![\w.])-(?=\d)")
NUMBER = re.compile(r"(?<![\w.])\d+(?:[.,]\d+)?")


def signs(s: str) -> list[str]:
    """Comparators, equals, ± and minus signs before a number, in order (on norm() text)."""
    return SIGNS.findall(norm(s))


def numbers(s: str) -> set[str]:
    """Numbers in s, decimal comma as point. Years (1900-2099) are left out: findings cite them."""
    return {m.replace(",", ".") for m in NUMBER.findall(norm(s)) if not re.fullmatch(r"(19|20)\d\d", m)}


def alnum_span(piece: str, text: str) -> str:
    """The stretch of text (after norm) whose letters and digits equal those of piece, or ''."""
    t = norm(re.sub("[¼½¾]", "", text))
    keep = [(i, ch) for i, ch in enumerate(t) if ch.isascii() and ch.isalnum()]
    flat = "".join(ch for _, ch in keep)
    q = alnum(piece)
    at = flat.find(q) if q else -1
    if at < 0:
        return ""
    return t[keep[at][0]:keep[at + len(q) - 1][0] + 1]


def count_on_page(piece: str, layouts: list[list[tuple[int, str]]], page: int) -> int:
    q = norm(piece)
    return max((norm(t).count(q) for pages in layouts for n, t in pages if n == page), default=0)


def pieces(quote: str) -> list[str]:
    """Exact pieces of a quote cell. If the cell holds quoted strings ("..." or “...”), only
    those count (text around them, like 'Table 4:', is a label); each is then split on an
    elision (' ... ' or ' … '). IMAGE: pieces are kept whole."""
    out = []
    for img in re.findall(r"IMAGE:[^·|]*", quote):
        out.append(img.strip())
    rest = re.sub(r"IMAGE:[^·|]*", " ", quote)
    quoted = re.findall(r'"([^"]+)"|“([^”]+)”', rest)
    chunks = [a or b for a, b in quoted] if quoted else re.split(r"\s·\s", rest)
    for chunk in chunks:
        for p in re.split(r"\s*(?:\.\.\.|…)\s*", chunk):
            p = p.strip().strip("'").strip()
            if re.sub(r"\W", "", p):  # pieces of one or two characters are kept and reported as SHORT
                out.append(p)
    return out


def check(md: str, layouts: list[list[tuple[int, str]]]) -> tuple[list[str], int]:
    if locate(CONTROL, layouts)[0]:
        raise SystemExit(2)
    lines, bad = [], 0
    rows = table_rows(md)
    if not rows:
        return ["row   - NOQUOTE no table with a quote column: nothing was checked"], 1
    for row, quote, page, finding in rows:
        claim = claimed_pages(page)
        ps = pieces(quote)
        if not ps:
            bad += 1
            lines.append(f"row {row:>3} EMPTY  claim={page or '-'}  {quote[:60] or '(empty quote cell)'}")
        for p in ps:
            if p.upper().startswith("IMAGE"):
                lines.append(f"row {row:>3} LOOK   claim={page or '-'}  {p[:70]}")
                continue
            if len(re.sub(r"\W", "", p)) < 3:
                bad += 1
                lines.append(f"row {row:>3} SHORT  claim={page or '-'}  {p!r}: quote the sentence around it")
                continue
            kind, hits = locate(p, layouts)
            if not kind:
                bad += 1
                lines.append(f"row {row:>3} MISS   claim={page or '-'}  {p[:80]}")
                continue
            known = [h for h in hits if h]
            if claim and known and not claim & set(known):
                bad += 1
                status = "PAGE"
            elif kind == "exact":
                status = "OK"
            else:
                spans = [alnum_span(p, t) for pages in layouts for n, t in pages if n in hits or not known]
                if any(s and signs(s) != signs(p) for s in spans):
                    bad += 1
                    status = "SIGN"
                else:
                    status = "OK~"
            also = f"  (also on {known})" if len(known) > 1 else ""
            twice = [h for h in known if count_on_page(p, layouts, h) > 1] if kind == "exact" else []
            also += "".join(f"  (twice on p. {h})" for h in twice)
            lines.append(f"row {row:>3} {status:<6} found={known or '?'} claim={page or '-'}{also}")
        missing = sorted(numbers(finding) - numbers(quote), key=lambda x: float(x))
        if missing:
            lines.append(f"row {row:>3} NUM    finding number(s) not in its quote: {', '.join(missing)}")
    return lines, bad


def self_test() -> int:
    # Two layouts of the same 3-page source: plain text keeps columns apart, -layout interleaves them.
    plain = [(1, "Results\nPeak torque was signiﬁcantly higher in the trained group (p < 0.05).\n"
                 "Sessions were supervised in the trained group.\n"),
             (2, "The effect was large and con-\nsistent across sessions. Fatigue rose after\n"),
             (3, "the third set in all participants. Values are mean ± SD. The change was 0.3 Nm.\n")]
    layout = [(1, "Results                      Left column text here\n"), (2, "x"), (3, "y")]
    md = "\n".join([
        "| Target | Finding | Verbatim quote | Page (PDF / printed) | Section |",
        "|---|---|---|---|---|",
        "| A | ligature | Peak torque was significantly higher | 1 | Results |",                # 1 OK
        "| A | hyphen | large and consistent across sessions | 2 | Results |",                  # 2 OK
        "| A | straddle | Fatigue rose after the third set | 2 | Results |",                     # 3 OK
        "| A | wrong page | Values are mean ± SD | 1 | Methods |",                        # 4 PAGE
        "| A | absent | Peak torque was lower in the control group | 1 | Results |",           # 5 MISS
        "| A | two pieces | trained group ... in all participants | 1 / 101 | Results |",    # 6 OK + PAGE
        "| A | image | IMAGE: Fig. 2 bars | 3 | Fig. 2 |",                                     # 7 LOOK
        "| A | decimal comma | (p < 0,05) | 1 | Results |",  # 8 OK~: same letters and digits, look at it
        "| A | alnum | group (p<0.05) | 1 | Results |",                                         # 9 OK~: same signs
        '| A | labelled, two pages | Table 1: "Peak torque was" · “Fatigue rose after” | 1/589; 2/590 | R |',  # 10 OK OK
        "| A | sign flipped | (p > 0.05) | 1 | Results |",                                       # 11 SIGN
        "| A | minus added | change was -0.3 Nm | 3 | Results |",                                # 12 SIGN
        "| A | empty |  | 1 | Results |",                                                       # 13 EMPTY
        "| A | short | 12 | 1 | Results |",                                                     # 14 SHORT
        "| A | torque rose 23% | Peak torque was significantly higher | 1 | Results |",         # 15 OK + NUM
    ])
    lines, bad = check(md, [plain, layout])
    want = ["OK", "OK", "OK", "PAGE", "MISS", "OK", "PAGE", "LOOK", "OK~", "OK~", "OK", "OK",
            "SIGN", "SIGN", "EMPTY", "SHORT", "OK", "NUM"]
    got = [ln.split()[2] for ln in lines]
    fails = 0
    if got != want:
        fails += 1
        print("FAIL statuses\n  want", want, "\n  got ", got)
        print("\n".join(lines))
    if bad != 7:
        fails += 1
        print(f"FAIL bad count: want 7, got {bad}")
    if not any("(twice on p. 1)" in ln for ln in lines):  # "trained group" is on page 1 twice
        fails += 1
        print("FAIL no 'twice on p. 1' warning")
    noq, nbad = check("| Target | Text | Page |\n|---|---|---|\n| A | Peak torque | 1 |", [plain])
    if nbad != 1 or "NOQUOTE" not in noq[0]:
        fails += 1
        print("FAIL a table without a quote column must fail:", noq, nbad)
    try:  # the control phrase must stop a broken matcher
        check(md, [[(1, CONTROL)]])
        fails += 1
        print("FAIL control phrase found but the run did not stop")
    except SystemExit as e:
        if e.code != 2:
            fails += 1
            print(f"FAIL control exit {e.code}")
    for cell, want_pages in (("1/589; 4/592", {1, 4}), ("PDF 112, 113 / pp. 99, 100", {112, 113}),
                             ("PDF 6-8 / pp. 353-355", {6, 7, 8}), ("3", {3}), ("n/a", set()),
                             ("PDF 8 / p. 355 (Table 1, rendered)", {8})):
        if claimed_pages(cell) != want_pages:
            fails += 1
            print(f"FAIL claimed_pages({cell!r}) = {claimed_pages(cell)}, want {want_pages}")
    if split_pages("a\fb\fc") != [(1, "a"), (2, "b"), (3, "c")]:
        fails += 1
        print("FAIL form-feed pages")
    if split_pages("===== PDF p7 / printed p12 =====\nx\n===== PDF p8 / printed p13 =====\ny\n")[1][0] != 8:
        fails += 1
        print("FAIL marker pages")
    print("self-test:", "PASS" if not fails else f"{fails} FAIL")
    return 1 if fails else 0


def main(argv: list[str]) -> int:
    if argv[1:] == ["--self-test"]:
        return self_test()
    if len(argv) != 3:
        print(__doc__)
        return 2
    md = Path(argv[1]).read_text(encoding="utf-8")
    layouts = read_source(Path(argv[2]))
    lines, bad = check(md, layouts)
    print("\n".join(lines))
    warn = sum(1 for ln in lines if " NUM " in ln)
    print(f"pieces: {len(lines) - warn} · failures (MISS PAGE SIGN SHORT EMPTY NOQUOTE): {bad}"
          f" · NUM warnings: {warn} · control phrase not found (matcher works)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
