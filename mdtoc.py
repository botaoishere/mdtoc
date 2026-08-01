#!/usr/bin/env python3
"""mdtoc: generate and keep a markdown table of contents in sync, in place.

Python 3 standard library only.
"""

from __future__ import annotations

import argparse
import re
import sys
import unicodedata

START_MARKER = "<!-- toc -->"
END_MARKER = "<!-- /toc -->"

ATX_RE = re.compile(r"^(?P<hashes>#{1,6})\s+(?P<title>.+?)\s*#*\s*$")
FENCE_RE = re.compile(r"^(?P<indent>\s{0,3})(?P<fence>`{3,}|~{3,})(?P<info>.*)$")
LINK_RE = re.compile(r"\[([^\]]*)\]\([^)]*\)")
IMAGE_RE = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
REFLINK_RE = re.compile(r"\[([^\]]*)\]\[[^\]]*\]")
HTML_TAG_RE = re.compile(r"<[^>]+>")
INLINE_CODE_RE = re.compile(r"`([^`]*)`")

# GitHub keeps letters, digits, hyphens, underscores and spaces. Everything else goes.
STRIP_RE = re.compile(r"[^\w\- ]", re.UNICODE)


def slugify(title, seen):
    """Reproduce GitHub's heading anchor rules, including duplicate suffixes."""
    text = IMAGE_RE.sub(r"\1", title)
    text = LINK_RE.sub(r"\1", text)
    text = REFLINK_RE.sub(r"\1", text)
    text = INLINE_CODE_RE.sub(r"\1", text)
    text = HTML_TAG_RE.sub("", text)
    text = unicodedata.normalize("NFC", text)
    text = text.strip().lower()
    text = STRIP_RE.sub("", text)
    text = text.replace(" ", "-")
    slug = text
    count = seen.get(slug, 0)
    seen[slug] = count + 1
    if count:
        slug = f"{slug}-{count}"
    return slug


def parse_headings(lines):
    """Yield (level, title, slug). Headings inside fenced code blocks are ignored."""
    seen = {}
    fence = None
    out = []
    for line in lines:
        m = FENCE_RE.match(line)
        if m:
            marker = m.group("fence")
            if fence is None:
                fence = (marker[0], len(marker))
                continue
            char, length = fence
            if marker[0] == char and len(marker) >= length and not m.group("info").strip():
                fence = None
            continue
        if fence is not None:
            continue
        h = ATX_RE.match(line)
        if not h:
            continue
        title = h.group("title").strip()
        if not title:
            continue
        out.append((len(h.group("hashes")), title, slugify(title, seen)))
    return out


def build_toc(headings, min_level, max_level, indent="  "):
    picked = [h for h in headings if min_level <= h[0] <= max_level]
    if not picked:
        return ""
    base = min(h[0] for h in picked)
    lines = []
    for level, title, slug in picked:
        label = INLINE_CODE_RE.sub(r"`\1`", title)
        label = IMAGE_RE.sub(r"\1", label)
        label = LINK_RE.sub(r"\1", label)
        label = label.replace("[", "\\[").replace("]", "\\]")
        lines.append(f"{indent * (level - base)}- [{label}](#{slug})")
    return "\n".join(lines)


def splice(text, toc):
    """Return the document with the TOC placed between the markers.

    Markers are inserted after the first H1 (or at the top) when absent.
    """
    lines = text.split("\n")
    block = [START_MARKER, "", toc, "", END_MARKER] if toc else [START_MARKER, END_MARKER]

    start = end = None
    fence = None
    for i, line in enumerate(lines):
        m = FENCE_RE.match(line)
        if m:
            marker = m.group("fence")
            if fence is None:
                fence = (marker[0], len(marker))
            elif marker[0] == fence[0] and len(marker) >= fence[1]:
                fence = None
            continue
        if fence is not None:
            continue
        stripped = line.strip().lower()
        if stripped == START_MARKER and start is None:
            start = i
        elif stripped == END_MARKER and start is not None and end is None:
            end = i
    if start is not None and end is not None and end > start:
        return "\n".join(lines[:start] + block + lines[end + 1:])

    insert_at = 0
    fence = None
    for i, line in enumerate(lines):
        m = FENCE_RE.match(line)
        if m:
            marker = m.group("fence")
            if fence is None:
                fence = (marker[0], len(marker))
            elif marker[0] == fence[0] and len(marker) >= fence[1]:
                fence = None
            continue
        if fence is not None:
            continue
        h = ATX_RE.match(line)
        if h and len(h.group("hashes")) == 1:
            insert_at = i + 1
            break
    while insert_at < len(lines) and not lines[insert_at].strip():
        insert_at += 1
    head = lines[:insert_at]
    prefix = [] if (head and not head[-1].strip()) else [""]
    return "\n".join(head + prefix + block + [""] + lines[insert_at:])


def main(argv=None):
    p = argparse.ArgumentParser(
        prog="mdtoc.py",
        description="Generate and keep a markdown table of contents in sync, in place.",
    )
    p.add_argument("file", help="markdown file to read")
    p.add_argument("--in-place", action="store_true",
                   help="write the TOC into the file between the toc markers")
    p.add_argument("--check", action="store_true",
                   help="exit 1 if the file's TOC is stale, write nothing (for CI)")
    p.add_argument("--min-level", type=int, default=2, help="lowest heading level to include")
    p.add_argument("--max-level", type=int, default=4, help="highest heading level to include")
    p.add_argument("--indent", default="  ", help="indent unit per nesting level")
    args = p.parse_args(argv)

    if not 1 <= args.min_level <= args.max_level <= 6:
        print("levels must satisfy 1 <= min-level <= max-level <= 6", file=sys.stderr)
        return 2

    try:
        with open(args.file, encoding="utf-8") as fh:
            original = fh.read()
    except OSError as exc:
        print(f"cannot read {args.file}: {exc}", file=sys.stderr)
        return 2

    headings = parse_headings(original.split("\n"))
    toc = build_toc(headings, args.min_level, args.max_level, args.indent)

    if args.check:
        updated = splice(original, toc)
        if updated != original:
            print(f"{args.file}: table of contents is out of date", file=sys.stderr)
            return 1
        print(f"{args.file}: table of contents is up to date")
        return 0

    if args.in_place:
        updated = splice(original, toc)
        if updated == original:
            print(f"{args.file}: already up to date")
            return 0
        with open(args.file, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(updated)
        print(f"{args.file}: updated ({len(toc.splitlines())} entries)")
        return 0

    if not toc:
        print(f"no headings between level {args.min_level} and {args.max_level}",
              file=sys.stderr)
        return 0
    print(toc)
    return 0


if __name__ == "__main__":
    sys.exit(main())
