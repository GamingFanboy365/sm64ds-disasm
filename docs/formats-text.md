# Messages

All text that the game prints with a font is in
`data/message/msg_data_<language>.bin`, one file per language, LZ77 packed.
Text drawn as graphics is not (`formats-2d.md`).

    python3 tools/text.py roms/us.nds

writes `build/assets/<release>/text/<language>.json` and `.txt`, and
`summary.json`, which lists the messages that are blank in one language and
not in another. Numbers are little endian unless it says otherwise. Addresses
are those of the USA release (`us`).

## File

| offset | type | meaning |
|---|---|---|
| 0x00 | char[8] | `GSEM1gmb` |
| 0x08 | u32 | size of the file, one more than there is |
| 0x0c | u32 | number of sections, 2 |
| 0x10 | u32 | encoding, see below |
| 0x14 | | unknown, 0 |
| 0x20 | | sections |

A section starts with a name of four letters and a u32 size that includes
these eight bytes.

**`1FNI`**, the list of messages: u16 number of messages, u16 64, u32 0, then
8 bytes for each message. The 64 looks like the size of an entry and is not;
the program also steps by 8.

| offset | type | meaning |
|---|---|---|
| 0x00 | u32 | offset of the text in `1TAD` |
| 0x04 | u16 | width of the box in pixels |
| 0x06 | u8 | rows on a page |
| 0x07 | u8 | 0 |

**`1TAD`**, the text. A message is found by its number only; there are no
names.

## Characters

| encoding | files | bytes per character |
|---|---|---|
| 3 | `jpn` and `nes` | 1 |
| 1 | `eng`, `frn`, `gmn`, `itl`, `spn` | 1 |
| 2 | `hn` (Korean) | 2, high byte first |
| 4 | `zh` (Chinese) | 2, high byte first |

A character code is the position of the glyph in the font, so it can be read
from the font sheets that `tools/graphics2d.py` draws. `tools/text.py` knows
the western font and the signs. It has no lists of the Japanese, Korean and
Chinese characters, because those would be long copies from the ROM; it writes
their codes instead, unless you put the lists into `build/characters.json`
(described in the tool). The western font is digits, capitals, a few signs and small letters
from 0 on, and from 0x50 on the upper half of code page 1252 in its own order.
The Japanese font has its own order. The Korean font is a group of syllables
in no order followed by two sorted groups. The Chinese font is mostly in the
order of the GB 2312 standard, with later additions at the end. The Korean and
Chinese fonts start with the same characters as the western one.

There is a second source for a part of these tables: to print the name of the
console's owner the program converts UTF-16 to character codes, with tables at
0x20737e0 and 0x20739e0. They agree with the readings.

## Codes from 0xfc on

| code | meaning |
|---|---|
| 0xfc | space, in two-byte text only, and only one byte |
| 0xfd | new line |
| 0xfe | control code |
| 0xff | end |

A control code is 0xfe, u8 length of the whole code, u8 type, u16 value (high
byte first), and possibly more bytes. The functions for the types are in a
table at 0x209039c. In two-byte text a control code has one more byte that is
only filling.

| type | value | meaning | written as |
|---|---|---|---|
| 1 | 0 | a number; the next byte says which: 0 stars still missing, 1 keys, 2 rabbits still missing. The byte behind it is the number wanted | `{stars missing to N}`, `{key count:N}`, `{rabbits missing to N}` |
| 1 | 1 | name of the console's owner | `{user name}` |
| 2 | 0 to 3 | marks the choices of a question | `{choice:N}` |
| 3 | 0 to 6 | pictures of the pad and the buttons | `{+}`, `{A}`, ... |

Two parts of the program print messages. Only one of them knows the count of
the rabbits.

The tool writes a character it cannot read as `{0x..}` and a control code it
does not know as `{fe..}` with all its bytes. Neither happens in a known
release.

## Differences between the releases

- Every file has 711 messages, with two exceptions. The Korean `hn` has one
  more at the end. The Chinese release's `spn` has 715: four blank entries
  were put in between, at 12, 309, 310 and 696, so its numbers no longer match
  those of the other languages.
- `eng`, `frn`, `gmn` and `itl` say the same in the European, Korean and
  Chinese releases.
- The USA and Japan releases all have both `jpn` and `nes`. The `jpn` of the
  first USA release is an older version; 17 messages differ from the one in
  all later releases.
- `summary.json` has the lists of blank messages. The Korean release has no
  mini-games, and `hn` is blank where their messages are.
