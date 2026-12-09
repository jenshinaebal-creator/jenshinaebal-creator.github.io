#!/usr/bin/env python3
"""Render write-ups/src/*.md into write-ups/sober.html.

Dependency-free by design: the site is static, and the markdown used in these
documents is a small, fixed subset (headings, paragraphs, lists, GFM tables,
fenced code, horizontal rules, inline code/bold/italic/links). Anything outside
that subset is escaped, never trusted.

Usage: python3 write-ups/tools/build.py
"""

import html
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "write-ups" / "src"
OUT = ROOT / "write-ups" / "sober.html"

# Order, anchors, and one-line summaries for the table of contents.
CHAPTERS = [
    ("MAIN.md", "how-it-works",
     "The whole stack: an Android compatibility runtime, not an emulator."),
    ("Local_lua_engine.md", "luau-engine",
     "Where Luau lives in libroblox.so, the offsets that matter, and what is closed."),
    ("Shim.md", "chunk-environment",
     "exec/shim.lua — the environment contract every user chunk is handed."),
    ("Live_injection.md", "live-injection",
     "Attaching to a running client, and the walls that hold when you try."),
    ("Capability_sandbox.md", "capability-sandbox",
     "The Roblox capability mask that stops injected bytecode touching Instances."),
    ("UNC_level.md", "unc-level",
     "A measured UNC baseline against the level-6 target, and what caps it."),
    ("Rendering.md", "rendering",
     "Drawing, overlays, ESP — the Roblox-UI route, and what Wayland rules out."),
    ("Network_death.md", "network-death",
     "The EAFNOSUPPORT kill switch: cause, evidence, fix."),
]

DOC_IDS = {name: "doc-" + slug for name, slug, _ in CHAPTERS}

PAGE_TITLE = "Sober"
PAGE_LEDE = (
    "Reverse-engineering notes on VinegarHQ's Roblox runtime: a Flatpak app that "
    "runs Roblox's own x86-64 Android client natively on Linux, with a bionic ABI "
    "shim, a hand-rolled ELF loader, and a Vulkan extension that does not exist "
    "on this platform."
)
PAGE_DESCRIPTION = (
    "How Sober runs Roblox's x86-64 Android client natively on Linux. "
    "Eight documents reverse-engineered from a live process."
)

FENCE_RE = re.compile(r"^\s*```\s*([\w+#.-]*)\s*$")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
LIST_RE = re.compile(r"^(\s*)([-*+]|\d+[.)])\s+(.*)$")
HR_RE = re.compile(r"^\s*(?:-{3,}|\*{3,}|_{3,})\s*$")
TABLE_SEP_RE = re.compile(r"^[\s|:-]+$")
CODE_SPAN_RE = re.compile(r"(`+)(.+?)\1", re.S)
LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
STRONG_RE = re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*")
EM_RE = re.compile(r"(?<![\w*])\*(?![\s*])([^*]+?)(?<![\s*])\*(?![\w*])")
TAG_RE = re.compile(r"<[^>]+>")


# --------------------------------------------------------------------------
# inline


def escape(text):
    return html.escape(text, quote=False)


def inline(text):
    """Code spans are stashed first, so `lua_State*` never reaches emphasis
    and bold markers are free to span a code span (`**not <code>x</code>**`)."""
    codes = []

    def stash(match):
        code = match.group(2)
        if len(code) > 1 and code.startswith(" ") and code.endswith(" ") and code.strip():
            code = code[1:-1]
        codes.append("<code>" + escape(code) + "</code>")
        return "\x00%d\x00" % (len(codes) - 1)

    text = CODE_SPAN_RE.sub(stash, text)
    text = escape(text)
    text = LINK_RE.sub(_link, text)
    text = STRONG_RE.sub(r"<strong>\1</strong>", text)
    text = EM_RE.sub(r"<em>\1</em>", text)
    return re.sub(r"\x00(\d+)\x00", lambda m: codes[int(m.group(1))], text)


def _link(match):
    label, url = match.group(1), match.group(2)
    if re.match(r"^[a-z][a-z0-9+.-]*:", url, re.I) and not url.lower().startswith(
        ("http://", "https://", "mailto:")
    ):
        return label
    return '<a href="%s">%s</a>' % (html.escape(url, quote=True), label)


def slugify(text):
    text = html.unescape(TAG_RE.sub("", text))
    text = re.sub(r"[`*_]", "", text)
    text = text.lower()
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    return text or "section"


# --------------------------------------------------------------------------
# tables


def split_row(line):
    """Split on pipes that are outside code spans; a `\\|` is a literal pipe."""
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith("\\|"):
        s = s[:-1]

    cells, buf, fence, i = [], [], 0, 0
    while i < len(s):
        ch = s[i]
        if ch == "`":
            j = i
            while j < len(s) and s[j] == "`":
                j += 1
            run = j - i
            if fence == 0:
                fence = run
            elif fence == run:
                fence = 0
            buf.append(s[i:j])
            i = j
            continue
        if ch == "\\" and i + 1 < len(s) and s[i + 1] == "|":
            buf.append("|")
            i += 2
            continue
        if ch == "|" and fence == 0:
            cells.append("".join(buf))
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    cells.append("".join(buf))
    return [c.strip() for c in cells]


def is_table_start(lines, i):
    if i + 1 >= len(lines):
        return False
    if not lines[i].strip().startswith("|"):
        return False
    sep = lines[i + 1].strip()
    return bool(sep) and "-" in sep and bool(TABLE_SEP_RE.match(sep)) and "|" in sep


def render_table(header, rows, alignments):
    out = ['<div class="table-wrap"><table>', "<thead><tr>"]
    for cell, align in zip(header, alignments):
        style = ' style="text-align:%s"' % align if align else ""
        out.append("<th%s>%s</th>" % (style, inline(cell)))
    out.append("</tr></thead><tbody>")
    for row in rows:
        out.append("<tr>")
        for cell, align in zip(row, alignments):
            style = ' style="text-align:%s"' % align if align else ""
            out.append("<td%s>%s</td>" % (style, inline(cell)))
        out.append("</tr>")
    out.append("</tbody></table></div>")
    return "".join(out)


def parse_alignments(sep):
    cells = split_row(sep)
    aligns = []
    for cell in cells:
        cell = cell.strip()
        if cell.startswith(":") and cell.endswith(":"):
            aligns.append("center")
        elif cell.endswith(":"):
            aligns.append("right")
        elif cell.startswith(":"):
            aligns.append("left")
        else:
            aligns.append("")
    return aligns


# --------------------------------------------------------------------------
# block parser


def parse_list(lines, i, indent, headings):
    ordered = bool(re.match(r"^\s*\d+[.)]\s", lines[i]))
    items = []
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            j = i + 1
            while j < len(lines) and not lines[j].strip():
                j += 1
            nxt = lines[j] if j < len(lines) else ""
            m = LIST_RE.match(nxt)
            if m and len(m.group(1)) >= indent:
                i = j
                continue
            break
        if FENCE_RE.match(line) or HEADING_RE.match(line) or HR_RE.match(line):
            break
        match = LIST_RE.match(line)
        if match:
            level = len(match.group(1))
            if level > indent + 1:
                sub, i = parse_list(lines, i, level, headings)
                if not items:
                    items.append({"text": [], "children": []})
                items[-1]["children"].append(sub)
                continue
            if level < indent:
                break
            items.append({"text": [match.group(3)], "children": []})
            i += 1
            continue
        level = len(line) - len(line.lstrip(" "))
        if items and level >= indent:
            items[-1]["text"].append(line.strip())
            i += 1
            continue
        break

    tag = "ol" if ordered else "ul"
    chunks = ["<%s>" % tag]
    for item in items:
        text = inline(" ".join(part for part in item["text"] if part))
        chunks.append("<li>%s%s</li>" % (text, "".join(item["children"])))
    chunks.append("</%s>" % tag)
    return "".join(chunks), i


def render(markdown, shift=1):
    lines = markdown.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out = []
    seen = {}
    i = 0
    n = len(lines)

    def anchor(text):
        base = slugify(text)
        count = seen.get(base, 0)
        seen[base] = count + 1
        return base if count == 0 else "%s-%d" % (base, count + 1)

    while i < n:
        line = lines[i]

        if not line.strip():
            i += 1
            continue

        fence = FENCE_RE.match(line)
        if fence:
            lang = fence.group(1)
            i += 1
            body = []
            while i < n and not FENCE_RE.match(lines[i]):
                body.append(lines[i])
                i += 1
            i += 1  # closing fence
            cls = ' class="language-%s"' % lang if lang else ""
            out.append("<pre><code%s>%s</code></pre>" % (cls, escape("\n".join(body))))
            continue

        heading = HEADING_RE.match(line)
        if heading:
            level = min(len(heading.group(1)) + shift, 6)
            text = heading.group(2)
            out.append('<h%d id="%s">%s</h%d>' % (level, anchor(text), inline(text), level))
            i += 1
            continue

        if HR_RE.match(line) and line.strip():
            out.append("<hr>")
            i += 1
            continue

        if is_table_start(lines, i):
            header = split_row(lines[i])
            aligns = parse_alignments(lines[i + 1])
            i += 2
            rows = []
            while i < n and lines[i].strip().startswith("|"):
                rows.append(split_row(lines[i]))
                i += 1
            width = len(header)
            rows = [(row + [""] * width)[:width] for row in rows]
            aligns = (aligns + [""] * width)[:width]
            out.append(render_table(header, rows, aligns))
            continue

        if LIST_RE.match(line):
            indent = len(LIST_RE.match(line).group(1))
            block, i = parse_list(lines, i, indent, [])
            out.append(block)
            continue

        # paragraph: consume until a blank line or the start of another block
        para = [line.strip()]
        i += 1
        while i < n:
            nxt = lines[i]
            if not nxt.strip():
                break
            if (
                FENCE_RE.match(nxt)
                or HEADING_RE.match(nxt)
                or HR_RE.match(nxt)
                or LIST_RE.match(nxt)
                or is_table_start(lines, i)
            ):
                break
            para.append(nxt.strip())
            i += 1
        out.append("<p>%s</p>" % inline(" ".join(para)))

    return "\n".join(out)


# --------------------------------------------------------------------------
# document + page assembly


def link_cross_references(body):
    pattern = re.compile(r"\b(%s)\b" % "|".join(re.escape(name) for name in DOC_IDS))

    def swap(chunk):
        def repl(match):
            name = match.group(1)
            return '<a href="#%s">%s</a>' % (DOC_IDS[name], name)

        return pattern.sub(repl, chunk)

    parts = re.split(r"(<pre>.*?</pre>)", body, flags=re.S)
    return "".join(part if part.startswith("<pre>") else swap(part) for part in parts)


def plain(text):
    text = re.sub(r"<[^>]+>", "", text)
    return html.unescape(text)


TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} | Write-ups</title>
<meta name="description" content="{description}">
<link rel="stylesheet" href="../assets/site.css">
</head>
<body>
<main class="wide article">

  <nav class="tabs" aria-label="Sections">
    <a href="../index.html">About</a>
    <a href="../index.html#projects">Projects</a>
    <a href="../write-ups.html" aria-current="page">Write-ups</a>
  </nav>

  <p class="corner-note">
    <span>Report &middot; {count} documents</span>
    <span>reverse-engineered from a live process</span>
    <span>2026-11-27 &middot; Sober 1.8.0 &middot; x86-64 Linux</span>
  </p>

  <h1>{title}</h1>
  <p class="lede">{lede}</p>

  <nav class="toc" aria-label="Contents">
    <h2>Contents</h2>
    <ol>
{chapters}
    </ol>
  </nav>

{body}

  <footer>
    <p><a href="../write-ups.html">All write-ups</a> &middot; <a href="https://github.com/jenshinaebal-creator">GitHub</a></p>
  </footer>

</main>
</body>
</html>
"""


def build():
    missing = [name for name, _, _ in CHAPTERS if not (SRC / name).exists()]
    if missing:
        sys.exit("missing sources: " + ", ".join(missing))

    sections = []
    toc = []
    for number, (name, slug, blurb) in enumerate(CHAPTERS, start=1):
        markdown = (SRC / name).read_text(encoding="utf-8")
        body = link_cross_references(render(markdown, shift=1))

        first_heading = re.search(r"<h2[^>]*>(.*?)</h2>", body, re.S)
        heading = plain(first_heading.group(1)) if first_heading else name[:-3]
        doc_id = DOC_IDS[name]

        sections.append(
            '<section class="chapter" id="%s">\n'
            '  <p class="chapter-meta">%02d &middot; %s</p>\n'
            "%s\n"
            "</section>" % (doc_id, number, escape(name), body)
        )
        toc.append(
            '      <li><div><a href="#%s">%s</a>'
            '<span class="blurb">%s</span></div></li>'
            % (doc_id, escape(heading), escape(blurb))
        )

    page = TEMPLATE.format(
        title=escape(PAGE_TITLE),
        description=html.escape(PAGE_DESCRIPTION, quote=True),
        lede=escape(PAGE_LEDE),
        count=len(CHAPTERS),
        chapters="\n".join(toc),
        body="\n\n".join(sections),
    )
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(page, encoding="utf-8")
    print("wrote %s (%d bytes, %d chapters)" % (OUT.relative_to(ROOT), len(page), len(CHAPTERS)))


if __name__ == "__main__":
    build()
