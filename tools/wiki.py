#!/usr/bin/env python3
"""Build the wiki.

    python3 tools/wiki.py               pages as they are, without a ROM
    python3 tools/wiki.py roms/us.nds   with names and pictures from the ROM
    python3 tools/wiki.py --check       look for mistakes, write nothing

The pages are MediaWiki text. wiki/<Title>.wiki is the page for everybody,
wiki/technical/<Title>.wiki the one about the program behind the same thing;
it gets the title "<Title>/Technical". The files in docs/ become pages as well
(DOCS below), so nothing has to be written twice.

Three things come out, all in build/wiki/:

    html/       pages to read in a browser, start with index.html
    wikitext/   one text per page, for pasting into a MediaWiki
    import.xml  all pages at once, for Special:Import of a MediaWiki

Text and pictures of the game are not in the pages. They are asked for with
templates, which are filled from the ROM, or replaced by something plain when
there is none:

    {{func|NAME}}               a function or variable from annotations/, with
                                its address; MODULE:ADDRESS works too
    {{star|COURSE|NUMBER}}      name of a star, course 1 to 15, star 1 to 7
    {{message|NUMBER}}          a message
    {{picture|PATH|CAPTION}}    a file below build/assets/<release>/, there
                                after the extractor for it was run
    {{objects|LEVEL}}           table of the objects in a level, there after
                                tools/levels.py was run
"""

import argparse
import collections
import glob
import html
import json
import os
import re
import shutil
import sys
import xml.sax.saxutils

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import annotations  # noqa: E402
import lz77         # noqa: E402
import ndsrom       # noqa: E402
import releases     # noqa: E402
import text         # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAIN = "Main Page"
TECHNICAL = "/Technical"
# File in docs/: title of the page.
DOCS = {
    "releases": "Versions" + TECHNICAL,
    "unused": "Unused content" + TECHNICAL,
    "bugs": "Bugs" + TECHNICAL,
    "tested": "Tests in the running game" + TECHNICAL,
    "formats-2d": "2D graphics files",
    "formats-3d": "3D model files",
    "formats-collision": "Collision files",
    "formats-levels": "Level files",
    "formats-particles": "Particle files",
    "formats-sound": "Sound files",
    "formats-text": "Message files",
}
DOCS_CATEGORY = "File formats"
FIRST_STAR_NAME = 0x1B4         # message: names, seven for each course
MESSAGES = {"us": "nes", "us1": "nes", "demo": "nes", "jp": "jpn",
            "jp1": "jpn", "eu": "eng", "cn": "zh", "kr": "hn"}
TEMPLATE = re.compile(r"\{\{([^{}|]+)((?:\|[^{}]*)?)\}\}")
LINK = re.compile(r"\[\[([^\[\]|]+)(?:\|([^\[\]]*))?\]\]")


class WikiError(ValueError):
    pass


def template_values(name, rest):
    """The caption of a picture may have links with bars of their own."""
    return rest.split("|", 2 if name == "picture" else -1)[1:]


def replace_templates(source, replace):
    """Templates can stand inside others: from the inside out."""
    while True:
        done = TEMPLATE.sub(lambda m: replace(m[1], template_values(m[1],
                                                                    m[2])),
                            source)
        if done == source:
            return done
        source = done


# -- docs/ to wiki text ------------------------------------------------------

def inline_markdown(line):
    out = []
    for i, part in enumerate(re.split(r"`([^`]*)`", line)):
        if i % 2:
            out.append("<code><nowiki>%s</nowiki></code>" % part)
            continue
        part = re.sub(r"\*\*(.+?)\*\*", r"'''\1'''", part)

        def link(match):
            name = os.path.splitext(os.path.basename(match[2]))[0]
            if name not in DOCS:
                raise WikiError("docs/ link to %s" % match[2])
            return "[[%s|%s]]" % (DOCS[name], match[1])
        out.append(re.sub(r"\[([^\]]+)\]\(([^)]+)\)", link, part))
    return "".join(out)


def from_markdown(source):
    """The part of Markdown that docs/ uses, as wiki text."""
    out, lines, i = [], source.split("\n"), 0

    def gather(first, i, indent):
        """The lines that go on with the one above."""
        while i < len(lines) and lines[i].strip() and (
                lines[i].startswith(" " * indent) if indent else
                not re.match(r"#|\||```|[-*] |\d+\. ", lines[i])) \
                and not re.match(r" *([-*]|\d+\.) ", lines[i]):
            first += " " + lines[i].strip()
            i += 1
        return first, i

    in_list = False
    while i < len(lines):
        line = lines[i]
        i += 1
        item = re.match(r"( *)([-*]|\d+\.) +(.*)", line)
        if line.startswith("```"):
            block = []
            while i < len(lines) and not lines[i].startswith("```"):
                block.append(lines[i])
                i += 1
            i += 1
            out.append("<pre>%s</pre>" % "\n".join(block))
        elif re.match("#+ ", line):
            depth = len(line) - len(line.lstrip("#"))
            if depth > 1:
                bar = "=" * depth
                out.append("%s %s %s" % (
                    bar, inline_markdown(line[depth:].strip()), bar))
        elif line.startswith("|"):
            rows = [line]
            while i < len(lines) and lines[i].startswith("|"):
                rows.append(lines[i])
                i += 1
            out.append('{| class="wikitable"')
            for n, row in enumerate(rows):
                if n == 1:
                    continue
                cells = [inline_markdown(c.strip()) for c in
                         row.strip().strip("|").split("|")]
                mark = "!" if n == 0 else "|"
                out += ["|-", "%s %s" % (mark, (" %s " % (mark * 2))
                                         .join(cells))]
            out.append("|}")
        elif item:
            in_list = True
            body, i = gather(item[3], i, len(item[1]) + 2)
            mark = "*" if item[2] in "-*" else "#"
            out.append("%s %s" % (mark * (len(item[1]) // 2 + 1),
                                  inline_markdown(body)))
            continue
        elif line.startswith("    ") and not in_list:
            block = [line[4:]]
            while i < len(lines) and (lines[i].startswith("    ")
                                      or not lines[i]):
                block.append(lines[i][4:])
                i += 1
            out.append("<pre>%s</pre>" % "\n".join(block).rstrip())
            out.append("")
        elif line.strip():
            body, i = gather(line.strip(), i, 0)
            out.append(inline_markdown(body))
        else:
            out.append("")
            following = lines[i] if i < len(lines) else ""
            if not re.match(r" *([-*]|\d+\.) ", following):
                in_list = False
            continue
        in_list = False
    return "\n".join(out).strip() + "\n"


# -- pages -------------------------------------------------------------------

def read_pages(root=ROOT):
    """{title: wiki text}, without the links between the two tiers."""
    pages = {}
    for folder, tail in (("", ""), ("technical", TECHNICAL)):
        for path in sorted(glob.glob(os.path.join(root, "wiki", folder,
                                                  "*.wiki"))):
            title = os.path.basename(path)[:-5].replace("_", " ") + tail
            with open(path, encoding="utf-8") as source:
                pages[title] = source.read()
    for name, title in DOCS.items():
        path = os.path.join(root, "docs", name + ".md")
        if not os.path.exists(path):
            continue
        with open(path, encoding="utf-8") as source:
            pages[title] = "%s\n[[Category:%s]]\n" % (
                from_markdown(source.read()),
                "Technical" if title.endswith(TECHNICAL) else DOCS_CATEGORY)
    return pages


def companion(title):
    return title[:-len(TECHNICAL)] if title.endswith(TECHNICAL) \
        else title + TECHNICAL


def headings(source):
    return re.findall(r"^=+ *(.*?) *=+ *$", source, re.M)


def categories(source):
    return re.findall(r"\[\[Category:([^\]|]+)\]\]", source)


def without_code(source):
    """Nothing inside <nowiki> or <pre> is a link or a template."""
    return re.sub(r"<(nowiki|pre)>.*?</\1>", "", source, flags=re.S)


def function_table(root=ROOT):
    """{name or MODULE:ADDRESS: (name, MODULE:ADDRESS)}"""
    table = {}
    for side in ("arm7", "arm9"):       # the ARM9 wins for a common name
        for entry in annotations.read(side, root):
            place = "%s:%08x" % (entry.module, entry.addr)
            table[place] = entry.name or place, place
            if entry.name:
                table[entry.name] = table[place]
    return table


def check(pages, functions):
    """[(title, complaint)]"""
    wrong, linked = [], {MAIN}
    known = {"func": 1, "star": 2, "message": 1, "picture": 2, "objects": 1}
    if MAIN not in pages:
        wrong.append((MAIN, "is missing"))
    for title, whole in pages.items():
        source = without_code(whole)
        if not categories(source) and title != MAIN:
            wrong.append((title, "has no category"))
        for target, _ in LINK.findall(source):
            if target.startswith("Category:"):
                continue
            page, _, section = target.partition("#")
            page = page or title
            if page not in pages:
                wrong.append((title, "links to the missing page " + page))
                continue
            if page != title:
                linked.add(page)
            if section and section not in headings(pages[page]):
                wrong.append((title, "links to the missing section " + target))
        used = []
        rest = replace_templates(
            source, lambda name, values: used.append((name, values)) or "")
        for name, values in used:
            if known.get(name) != len(values):
                wrong.append((title, "template {{%s}}" % "|".join(
                    [name] + values)))
            elif name == "func" and values[0] not in functions:
                wrong.append((title, "unknown function " + values[0]))
            elif name == "star" and not (values[0].isdigit()
                                         and 1 <= int(values[0]) <= 15
                                         and values[1].isdigit()
                                         and 1 <= int(values[1]) <= 7):
                wrong.append((title, "no such star: " + "|".join(values)))
        for mark in ("{{", "}}"):
            if mark in rest:
                wrong.append((title, "a lone " + mark))
        if source.count("{|") != len(re.findall(r"^\|\}", source, re.M)):
            wrong.append((title, "a table without its end"))
        for tag in ("code", "nowiki", "pre"):
            if whole.count("<%s>" % tag) != whole.count("</%s>" % tag):
                wrong.append((title, "<%s> without its end" % tag))
    for title in pages:
        if title not in linked and companion(title) not in pages:
            wrong.append((title, "no page links here"))
    return wrong


# -- what comes from the ROM -------------------------------------------------

def nice_case(words):
    """Names are in capitals in the game."""
    small = {"the", "of", "on", "in", "to", "for", "with", "and", "a", "an",
             "into", "at", "from", "by", "over", "onto", "behind"}
    out = []
    for i, word in enumerate(words.split()):
        low = word.lower()
        if i and low in small:
            out.append(low)
            continue
        out.append(re.sub(r"(^|[-\"(])([a-z])",
                          lambda m: m[1] + m[2].upper(), low))
    return " ".join(out).replace("-Omb", "-omb")


class Source:
    """Fills the templates. `rom` is None when there is no ROM."""

    def __init__(self, functions, rom=None, release="", assets=""):
        self.functions = functions
        self.assets = assets
        self.messages = None
        self.pictures = {}          # path: name of the copy
        self.missing = collections.Counter()
        if rom is not None:
            wanted = "msg_data_%s.bin" % MESSAGES.get(release, "nes")
            for number, path in rom.names().items():
                if path.endswith(wanted):
                    self.messages = text.convert(
                        wanted, lz77.load(rom.file(number)))["messages"]

    def message(self, number):
        if self.messages and number < len(self.messages):
            words = " ".join(self.messages[number]["text"].split())
            return re.sub(r"\{[^}]*\}", "", words)
        self.missing["texts"] += 1
        return None

    def fill(self, name, values):
        if name == "func":
            label, place = self.functions[values[0]]
            return "<code>%s</code>%s" % (
                label, " (%s)" % place if label != place else "")
        if name == "star":
            course, number = map(int, values)
            words = self.message(FIRST_STAR_NAME + 7 * course - 8 + number)
            return "''%s''" % nice_case(words) if words else \
                "star %d" % number
        if name == "message":
            words = self.message(int(values[0], 0))
            return "''<nowiki>%s</nowiki>''" % words if words else \
                "message %s" % values[0]
        if name == "picture":
            path = os.path.join(self.assets, values[0])
            if not self.assets or not os.path.exists(path):
                self.missing["pictures"] += 1
                return ""
            copy = re.sub(r"[^A-Za-z0-9.]+", "_", values[0])
            self.pictures[path] = copy
            return "[[File:%s|thumb|%s]]" % (copy, values[1])
        if name == "objects":
            return self.objects(int(values[0]))
        raise WikiError("template " + name)

    def objects(self, level):
        found = glob.glob(os.path.join(self.assets, "levels",
                                       "%02d_*.json" % level)) \
            if self.assets else []
        if not found:
            self.missing["object tables"] += 1
            return "''Run tools/levels.py on your ROM to see the table of " \
                   "objects here.''"
        with open(found[0], encoding="utf-8") as source:
            data = json.load(source)
        count = collections.Counter(
            item["name"] for kind in ("objects", "simple_objects")
            for item in data.get(kind, ()) if item.get("name"))
        rows = ['{| class="wikitable"', "|-", "! Object type !! In the level"]
        for name, number in sorted(count.items()):
            rows += ["|-", "| <code>%s</code> || %d" % (name, number)]
        return "\n".join(rows + ["|}"])


def expand(source, filler):
    """Fill every template that is not inside <nowiki> or <pre>."""
    parts = re.split(r"(<nowiki>.*?</nowiki>|<pre>.*?</pre>)", source,
                     flags=re.S)
    for i in range(0, len(parts), 2):
        parts[i] = replace_templates(parts[i], filler.fill)
    return "".join(parts)


# -- wiki text to HTML -------------------------------------------------------

def file_name(title):
    if title == MAIN:
        return "index.html"
    return re.sub(r"[^A-Za-z0-9]+", "_", title).strip("_") + ".html"


def anchor(words):
    return re.sub(r"[^A-Za-z0-9]+", "_", re.sub(r"<[^>]*>|'''?|\[\[|\]\]", "",
                                                words)).strip("_")


def inline(source, pages):
    """One stretch of wiki text without lists, tables or headings."""
    kept = []

    def keep(markup):
        kept.append(markup)
        return "\0%d\0" % (len(kept) - 1)

    source = re.sub(r"<nowiki>(.*?)</nowiki>",
                    lambda m: keep(html.escape(m[1], quote=False)), source,
                    flags=re.S)
    source = html.escape(source, quote=False)
    for tag in ("code", "sup", "sub", "small", "br"):
        source = re.sub("&lt;(/?%s ?/?)&gt;" % tag, r"<\1>", source)

    def link(match):
        target, label = match[1], match[2]
        if target.startswith("Category:"):
            return ""
        if target.startswith("File:"):
            return ""
        page, _, section = target.partition("#")
        address = (file_name(page) if page else "") + \
            ("#" + anchor(section) if section else "")
        return '<a href="%s"%s>%s</a>' % (
            address, "" if not page or page in pages else ' class="missing"',
            label or target)
    source = LINK.sub(link, source)
    source = re.sub(r"'''(.+?)'''", r"<b>\1</b>", source, flags=re.S)
    source = re.sub(r"''(.+?)''", r"<i>\1</i>", source, flags=re.S)
    while "\0" in source:
        source = re.sub("\0(\\d+)\0", lambda m: kept[int(m[1])], source)
    return source


PICTURE = re.compile(r"\[\[File:([^|\]]+)\|thumb\|"
                     r"((?:\[\[[^\]]*\]\]|[^\]])*)\]\]")


def to_html(source, pages):
    out, lists, paragraph = [], [], []

    def end_paragraph():
        if paragraph:
            words = inline("\n".join(paragraph), pages).strip()
            if words:
                out.append("<p>%s</p>" % words)
            paragraph.clear()

    def set_list(marks):
        """Open and close lists until exactly those of `marks` are open."""
        same = 0
        while same < min(len(lists), len(marks)) \
                and lists[same] == marks[same]:
            same += 1
        while len(lists) > same:
            out.append({"*": "</li></ul>", "#": "</li></ol>",
                        ":": "</dd></dl>"}[lists.pop()])
        if marks and len(marks) == same:
            out.append("</dd><dd>" if marks[-1] == ":" else "</li><li>")
        for mark in marks[same:]:
            out.append({"*": "<ul><li>", "#": "<ol><li>",
                        ":": "<dl><dd>"}[mark])
            lists.append(mark)

    blocks = []

    def keep_block(match):
        blocks.append("<pre>%s</pre>" % html.escape(match[1], quote=False))
        return "\n\1%d\n" % (len(blocks) - 1)

    source = re.sub(r"<pre>(.*?)</pre>", keep_block, source, flags=re.S)
    lines, i = source.split("\n"), 0
    while i < len(lines):
        line = lines[i]
        i += 1
        for name, caption in PICTURE.findall(line):
            end_paragraph()
            set_list("")
            out.append('<figure><img src="files/%s" alt=""><figcaption>%s'
                       "</figcaption></figure>"
                       % (name, inline(caption, pages)))
        line = PICTURE.sub("", line)
        heading = re.match(r"(=+) *(.*?) *\1 *$", line)
        item = re.match(r"([*#:]+) *(.*)", line)
        if item is None:
            set_list("")
        if line.startswith("\1"):
            end_paragraph()
            out.append(blocks[int(line[1:])])
        elif heading:
            end_paragraph()
            depth = min(len(heading[1]), 6)
            out.append('<h%d id="%s">%s</h%d>' % (
                depth, anchor(heading[2]), inline(heading[2], pages), depth))
        elif item:
            end_paragraph()
            set_list(item[1])
            out.append(inline(item[2], pages))
        elif line.startswith("{|"):
            end_paragraph()
            rows = []
            while i < len(lines) and not lines[i].startswith("|}"):
                rows.append(lines[i])
                i += 1
            i += 1
            out.append(table(rows, pages))
        elif re.match(r"-{4,}$", line):
            end_paragraph()
            out.append("<hr>")
        elif line.strip():
            paragraph.append(line)
        else:
            end_paragraph()
    end_paragraph()
    set_list("")
    return "\n".join(out)


def table(lines, pages):
    out, row = ["<div class='table'><table>"], []

    def end_row():
        if row:
            out.append("<tr>%s</tr>" % "".join(row))
            row.clear()
    for line in lines:
        if line.startswith("|+"):
            out.append("<caption>%s</caption>" % inline(line[2:].strip(),
                                                        pages))
        elif line.startswith("|-"):
            end_row()
        elif line[:1] in ("!", "|"):
            tag = "th" if line[0] == "!" else "td"
            # Links and templates are the only places with a bar of their own.
            cells = re.split(r"\|\||!!" if tag == "th" else r"\|\|", line[1:])
            row += ["<%s>%s</%s>" % (tag, inline(c.strip(), pages), tag)
                    for c in cells]
        elif row and line.strip():
            row[-1] = row[-1][:-5] + "<br>" + inline(line, pages) + \
                row[-1][-5:]
    end_row()
    out.append("</table></div>")
    return "\n".join(out)


STYLE = """
:root{--back:#fff;--text:#202122;--quiet:#54595d;--line:#c8ccd1;--soft:#f3f4f6;
--link:#0645ad;--mark:#c0392b}
@media(prefers-color-scheme:dark){:root{--back:#16181c;--text:#e4e6ea;
--quiet:#a2a9b1;--line:#3a3f47;--soft:#22252b;--link:#8ab4f8;--mark:#ff7b6b}}
*{box-sizing:border-box}
body{margin:0;background:var(--back);color:var(--text);
font:16px/1.6 system-ui,sans-serif;display:flex;flex-wrap:wrap}
nav{flex:0 0 15rem;padding:1.2rem;border-right:1px solid var(--line);
font-size:.9rem;position:sticky;top:0;height:100vh;overflow-y:auto}
nav ul{list-style:none;margin:0;padding:0}
nav input{width:100%;padding:.4rem;border:1px solid var(--line);
background:var(--back);color:var(--text);border-radius:4px;font:inherit}
nav .home{font-weight:700;font-size:1.05rem}
main{flex:1 1 30rem;min-width:0;max-width:62rem;padding:1.2rem 2rem 4rem}
a{color:var(--link);text-decoration:none}a:hover{text-decoration:underline}
a.missing{color:var(--mark)}
h1,h2{border-bottom:1px solid var(--line);font-weight:600;line-height:1.3}
h1{margin-top:0}h2{margin-top:2rem}
.tabs{display:flex;gap:1rem;font-size:.9rem;margin-bottom:1rem}
.tabs b{border-bottom:2px solid var(--link)}
code,pre{background:var(--soft);border-radius:3px;font-size:.88em;
font-family:ui-monospace,monospace}
code{padding:.1em .3em;overflow-wrap:anywhere}
pre{padding:.8rem;overflow-x:auto}
.table{overflow-x:auto;margin:1rem 0}
table{border-collapse:collapse}
th,td{border:1px solid var(--line);padding:.35rem .6rem;text-align:left;
vertical-align:top}
th{background:var(--soft)}
figure{float:right;clear:right;margin:0 0 1rem 1.2rem;padding:.4rem;
border:1px solid var(--line);background:var(--soft);max-width:16rem}
figure img{max-width:100%;display:block;margin:auto;image-rendering:auto}
figcaption{font-size:.82rem;color:var(--quiet)}
.categories{clear:both;margin-top:3rem;border-top:1px solid var(--line);
padding-top:.6rem;font-size:.85rem;color:var(--quiet)}
@media(max-width:50rem){nav{flex:1 0 100%;border-right:0;
border-bottom:1px solid var(--line);position:static;height:auto}
main{padding:1rem}figure{float:none;margin:1rem 0;max-width:100%}}
"""

SEARCH = """
if(innerWidth<800)document.querySelectorAll('nav details').forEach(
function(d){d.open=false});
var box=document.getElementById('search'),all=document.querySelectorAll(
'nav li');box.oninput=function(){var words=box.value.toLowerCase();
document.querySelectorAll('nav details').forEach(function(d){
if(words)d.open=true});
all.forEach(function(l){l.hidden=l.textContent.toLowerCase().indexOf(words)<0})}
"""


def page_html(title, source, pages, groups):
    base = title[:-len(TECHNICAL)] if title.endswith(TECHNICAL) else title
    tabs = ""
    if companion(title) in pages:
        names = ((base, "Overview"), (base + TECHNICAL, "Technical"))
        tabs = '<div class="tabs">%s</div>' % "".join(
            "<b>%s</b>" % label if page == title else
            '<a href="%s">%s</a>' % (file_name(page), label)
            for page, label in names)
    menu = "".join(
        "<details%s><summary>%s</summary><ul>%s</ul></details>" % (
            " open" if title in members or title == MAIN else "",
            html.escape(group), "".join(
                '<li><a href="%s">%s</a></li>' % (
                    file_name(m), html.escape(m.replace(TECHNICAL, "")))
                for m in members))
        for group, members in groups)
    kinds = categories(source)
    return """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>%s</title><link rel="stylesheet" href="style.css"></head>
<body><nav><a class="home" href="index.html">Super Mario 64 DS</a>
<p><input id="search" type="search" placeholder="Find a page"
aria-label="Find a page"></p>%s</nav>
<main>%s<h1>%s</h1>
%s
%s</main><script>%s</script></body></html>
""" % (html.escape(title), menu, tabs, html.escape(title),
       to_html(source, pages),
       '<p class="categories">%s</p>' % ", ".join(map(html.escape, kinds))
       if kinds else "", SEARCH)


# -- output ------------------------------------------------------------------

def group_pages(pages):
    """[(category, titles)], the technical ones last."""
    groups = collections.defaultdict(list)
    for title, source in pages.items():
        for kind in categories(source)[:1]:
            groups[kind].append(title)
    last = ("Technical", DOCS_CATEGORY)
    return [(kind, sorted(groups[kind])) for kind in
            sorted(groups, key=lambda k: (k in last, k))]


def with_tiers(title, source, pages):
    """The text for a MediaWiki, which has no tabs of ours."""
    other = companion(title)
    if other not in pages:
        return source
    if title.endswith(TECHNICAL):
        return ":''This page is about the program. For the game itself see " \
               "[[%s]].''\n\n%s" % (other, source)
    return ":''For the program behind this see [[%s]].''\n\n%s" % (
        other, source)


def import_file(pages):
    out = ['<mediawiki xmlns="http://www.mediawiki.org/xml/export-0.11/" '
           'version="0.11" xml:lang="en">']
    for title, source in pages.items():
        out.append("<page><title>%s</title><ns>0</ns><revision>"
                   "<model>wikitext</model><format>text/x-wiki</format>"
                   '<text xml:space="preserve">%s</text></revision></page>'
                   % (xml.sax.saxutils.escape(title),
                      xml.sax.saxutils.escape(source)))
    return "\n".join(out + ["</mediawiki>"]) + "\n"


def write(path, content):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as target:
        target.write(content)


def build(pages, filler, out):
    filled = {t: expand(s, filler) for t, s in pages.items()}
    # Pages that were taken out since the last time must not stay.
    for name in ("html", "wikitext"):
        shutil.rmtree(os.path.join(out, name), ignore_errors=True)
    groups = group_pages(filled)
    for title, source in filled.items():
        write(os.path.join(out, "html", file_name(title)),
              page_html(title, source, filled, groups))
    write(os.path.join(out, "html", "style.css"), STYLE.lstrip())
    ready = {t: with_tiers(t, s, filled) for t, s in filled.items()}
    for title, source in ready.items():
        write(os.path.join(out, "wikitext",
                           title.replace(" ", "_").replace("/", "__")
                           + ".wiki"), source)
    write(os.path.join(out, "import.xml"), import_file(ready))
    for path, copy in filler.pictures.items():
        target = os.path.join(out, "html", "files", copy)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copyfile(path, target)


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("rom", nargs="?")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--out", default=os.path.join(ROOT, "build", "wiki"))
    args = parser.parse_args()

    pages, functions = read_pages(), function_table()
    wrong = check(pages, functions)
    for title, complaint in wrong:
        print("%s: %s" % (title, complaint))
    if args.check or wrong:
        print("%d pages, %d mistakes" % (len(pages), len(wrong)))
        return 1 if wrong else 0
    filler = Source(functions)
    if args.rom:
        with open(args.rom, "rb") as source:
            data = source.read()
        release = releases.identify(data) or "us"
        filler = Source(functions, ndsrom.Rom(data), release,
                        os.path.join(ROOT, "build", "assets", release))
    build(pages, filler, args.out)
    print("%d pages, %d pictures -> %s" % (
        len(pages), len(filler.pictures),
        os.path.join(args.out, "html", "index.html")))
    if filler.missing:
        print("left out: " + ", ".join(
            "%d %s" % (n, what) for what, n in filler.missing.items())
            + (" (run the extractors, see README.md)" if args.rom
               else " (they need a ROM)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
