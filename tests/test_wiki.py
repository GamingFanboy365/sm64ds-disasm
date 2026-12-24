"""The wiki tool on made-up pages, and the real pages for mistakes."""

import os
import sys
import tempfile
import unittest
import xml.etree.ElementTree

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "tools"))

import wiki     # noqa: E402

FUNCTIONS = {"Jump": ("Jump", "main:02000000"),
             "main:02000000": ("Jump", "main:02000000")}


class Markdown(unittest.TestCase):
    def test_blocks(self):
        source = ("# Title\n\nOne line\nand its end, `a|b` and **bold**.\n\n"
                  "## Part\n\n- first\n  goes on\n- second\n  - inner\n\n"
                  "    code here\n\n| a | b |\n|---|---:|\n| 1 | `2` |\n\n"
                  "See [there](formats-sound.md).\n")
        self.assertEqual(wiki.from_markdown(source), (
            "One line and its end, <code><nowiki>a|b</nowiki></code> and "
            "'''bold'''.\n\n== Part ==\n\n* first goes on\n* second\n"
            "** inner\n\n<pre>code here</pre>\n\n"
            '{| class="wikitable"\n|-\n! a !! b\n|-\n'
            "| 1 || <code><nowiki>2</nowiki></code>\n|}\n\n"
            "See [[Sound files|there]].\n"))

    def test_unknown_link(self):
        with self.assertRaises(wiki.WikiError):
            wiki.from_markdown("[x](elsewhere.md)")


class Html(unittest.TestCase):
    def test_inline(self):
        self.assertEqual(
            wiki.inline("'''a''' ''b'' <code><nowiki>[[c]] < '''</nowiki>"
                        "</code> [[Page#The part|d]] [[Lost]] & <script>",
                        {"Page": ""}),
            "<b>a</b> <i>b</i> <code>[[c]] &lt; '''</code> "
            '<a href="Page.html#The_part">d</a> '
            '<a href="Lost.html" class="missing">Lost</a> '
            "&amp; &lt;script&gt;")

    def test_lists(self):
        self.assertEqual(
            wiki.to_html("* a\n** b\n* c\n# d\n\ntext", {}).replace("\n", ""),
            "<ul><li>a<ul><li>b</li></ul></li><li>c</li></ul>"
            "<ol><li>d</li></ol><p>text</p>")

    def test_table(self):
        page = '{| class="wikitable"\n! a !! b\n|-\n| 1 || [[P|q]]\n|}'
        self.assertIn("<tr><th>a</th><th>b</th></tr>\n<tr><td>1</td>"
                      '<td><a href="P.html">q</a></td></tr>',
                      wiki.to_html(page, {"P": ""}))


class Templates(unittest.TestCase):
    def test_without_rom(self):
        filler = wiki.Source(FUNCTIONS)
        self.assertEqual(
            wiki.expand("{{func|Jump}} {{star|2|3}} {{message|0x10}}"
                        "{{picture|x.png|y}} <nowiki>{{a}}</nowiki>", filler),
            "<code>Jump</code> (main:02000000) star 3 message 0x10 "
            "<nowiki>{{a}}</nowiki>")

    def test_with_messages(self):
        filler = wiki.Source(FUNCTIONS)
        filler.messages = [{"text": ""}] * (wiki.FIRST_STAR_NAME + 7) + [
            {"text": "OVER THE\nTOY-BOX’S {choice:1} WALL"}]
        self.assertEqual(filler.fill("star", ["2", "1"]),
                         "''Over the Toy-Box’s Wall''")

    def test_inside_another(self):
        with tempfile.TemporaryDirectory() as assets:
            with open(os.path.join(assets, "x.png"), "wb"):
                pass
            filler = wiki.Source(FUNCTIONS, assets=assets)
            page = wiki.expand("{{picture|x.png|[[A|b]], {{star|1|2}}}}",
                               filler)
        self.assertEqual(page, "[[File:x.png|thumb|[[A|b]], star 2]]")
        self.assertIn("<figcaption><a href=", wiki.to_html(page, {"A": ""}))


class Check(unittest.TestCase):
    def complaints(self, source):
        pages = {wiki.MAIN: "[[A]]", "A": source + "[[Category:Game]]",
                 "B": "== Part ==\n[[Category:Game]]"}
        return [w for t, w in wiki.check(pages, FUNCTIONS) if t == "A"]

    def test_good(self):
        self.assertEqual(self.complaints(
            "[[B#Part]] {{func|Jump}} {{picture|x|{{star|15|7}} [[B|c]]}}"), [])

    def test_bad(self):
        for source in ("[[C]]", "[[B#Other]]", "{{func|Run}}", "{{star|16|1}}",
                       "{{what|1}}", "{{func|Jump", "{|\n| a", "<code>"):
            self.assertEqual(len(self.complaints(source + " [[B]] ")), 1,
                             source)

    def test_real_pages(self):
        self.assertEqual(wiki.check(wiki.read_pages(), wiki.function_table()),
                         [])


class Build(unittest.TestCase):
    def test_files(self):
        pages = {wiki.MAIN: "[[A]]", "A": "a & b [[Category:Game]]",
                 "A/Technical": "x [[Category:Technical]]"}
        with tempfile.TemporaryDirectory() as out:
            wiki.build(pages, wiki.Source(FUNCTIONS), out)
            with open(os.path.join(out, "html", "A.html")) as f:
                page = f.read()
            self.assertIn('<a href="A_Technical.html">Technical</a>', page)
            tree = xml.etree.ElementTree.parse(
                os.path.join(out, "import.xml"))
            titles = [e.text for e in tree.iter() if e.tag.endswith("title")]
            self.assertEqual(titles, list(pages))
            self.assertTrue(os.path.exists(
                os.path.join(out, "wikitext", "A__Technical.wiki")))


if __name__ == "__main__":
    unittest.main()
