# The wiki

`python3 tools/wiki.py` turns the pages in this folder into a site in
`build/wiki/html/` and into files for a MediaWiki. With a ROM it also fills in
names and pictures: `python3 tools/wiki.py roms/us.nds`, after the extractors
listed in the main README were run. `python3 tools/wiki.py --check` finds dead
links and unknown functions, and the tests run it too.

## Two pages for a topic

- `wiki/<Title>.wiki` is for people who play the game: what a thing is, what it
  does, where it is found, with numbers where they help. No addresses, no names
  from the program.
- `wiki/technical/<Title>.wiki` is about the program: object types, classes,
  functions, tables, values and how they work together. It gets the title
  `<Title>/Technical`, and the two pages link to each other by themselves.

Topics that only exist inside the program have just a technical page.
Everything in `docs/` becomes a page too, so do not repeat it. Link to it.

## Rules for the text

- **Only what the program or its data show.** Every statement must have been
  read there, or seen in an emulator. What is only likely is marked as likely,
  and what is not known is left out.
- **Own words.** Nothing is taken from other sites, books or manuals, and none
  is named or linked.
- **Nothing copied from the ROM.** No messages, no tables, no pictures. The
  templates put them in from the reader's own ROM. The names of characters,
  courses and enemies are fine.
- **Plain, short sentences.** Say first what the thing is. Bold only for the
  subject of the page at its first mention and for the start of list entries.
- Values are those of the USA release unless the page says otherwise.
  Differences between the releases belong to the page they concern, with a link
  to [[Versions]].

## Form

MediaWiki text: `== Heading ==`, `'''bold'''`, `''italic''`, lists with `*`
and `#`, links with `[[Title]]` or `[[Title|words]]`, tables with
`{| class="wikitable"`. One paragraph is one line. The title of a page is the
name of its file, with `_` for spaces. Each page ends with one category, such
as `[[Category:Enemies]]`; a technical page has `[[Category:Technical]]`.

| template | becomes |
|---|---|
| `{{func\|NAME}}` | a function or variable from `annotations/` with its address |
| `{{star\|COURSE\|NUMBER}}` | the name of a star |
| `{{message\|NUMBER}}` | a message of the game |
| `{{picture\|PATH\|CAPTION}}` | a file from `build/assets/<release>/` |
| `{{objects\|LEVEL}}` | a table of the objects in a level |
