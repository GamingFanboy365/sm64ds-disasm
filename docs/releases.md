# The releases compared

Eight different ROMs are known to the tools (`tools/releases.py`). Everything
here comes from comparing them: files with their packing removed, functions
with `tools/match.py`, levels with the output of `tools/levels.py`.

| name | release | built (file `BUILDTIME`) |
|---|---|---|
| `us` | USA | 2004-10-15 23:29:24 |
| `jp` | Japan | 2004-10-25 18:50:33 |
| `us1` | USA and Australia, revision 1 | 2004-11-05 21:13:01 |
| `jp1` | Japan, revision 1 | 2004-11-09 12:31:12 |
| `demo` | USA kiosk demo | 2004-11-11 11:16:17 |
| `eu` | Europe | 2005-01-13 08:50:39 |
| `cn` | China | 2007-05-16 11:41:10 |
| `kr` | Korea | 2007-05-18 22:30:30 |

## Program

ARM9 functions, by `python3 tools/match.py A B`:

| | identical | changed | only in the first | only in the second |
|---|---:|---:|---:|---:|
| `us` to `jp` | 11017 | 324 | 32 | 38 |
| `us` to `us1` | 10932 | 406 | 35 | 43 |
| `jp` to `jp1` | 11181 | 193 | 5 | 12 |
| `us1` to `jp1` | 11268 | 110 | 3 | 8 |
| `us1` to `demo` | 11271 | 98 | 12 | 27 |
| `us1` to `eu` | 10806 | 551 | 24 | 53 |
| `eu` to `cn` | 11012 | 335 | 63 | 45 |
| `eu` to `kr` | 8089 | 979 | 2342 | 68 |

## The first USA release

The game was finished for the USA first, and every later release has these
corrections. Level data is the same in `us1`, `demo`, `jp` and `jp1`; `us`
differs from them in:

- **Castle, first floor (level 2):** the exit to level 35 became larger, from
  700 by 600 to 1200 by 1000, and moved a little. The model of the floor
  changed too.
- **Clock tower (level 27):** two camera positions, the model and the
  collision map.
- **Tiny-huge island (levels 24 and 25):** the collision maps.
- **Collision maps of objects:** `bk_transbar`, `dp_brock`, `c1_trap` and
  `ewb_ice_a`, `_b` and `_c`.
- **Models:** `high_mt_all`, `snow_mt_all`, `bk_transbar`, the sky `vr01` and
  the letters of the title, `texBank_U`.
- **Sound archive:** there are three versions of it: `us`, `jp`, and one for
  all others. Music and samples are the same in all three; some effects and
  two instrument banks are not. See [the sound formats](formats-sound.md).
- **Japanese text:** 17 messages. The USA releases also carry the Japanese
  message file.

## Revision 1 and the demo

- **`jp` to `jp1`:** only three files changed: the build date, the pictures of
  the game over screen and the sound archive. The rest is in the program.
- **`us1` to `demo`:** no file but the build date. The demo is all in the
  program. On the title screen (addresses of `demo`):
  - The buttons for the versus mode and the options do nothing. The routine for
    presses leaves out their numbers, 1 and 7 (ov007:020acebc).
  - A label "trial version" is drawn (ov007:020a5cd8). The picture for it is in
    every release but the first two, see [left over](unused.md).
  - When a visitor walks away from the picture that can be stretched and drawn
    on, the title comes back: after 7200 frames without input, or 36000 in all
    (ov007:020a6c24).

## Europe

- **Languages:** English, French, German, Italian and Spanish, each with its
  own messages and pictures. The message files of the USA releases (Japanese
  and English) are gone.
- **Levels:** four small corrections. A block in level 7 is tilted by one
  degree, a crusher in level 27 moved by 15 units on two axes, a "?" block in
  level 33 by 50 units, and three surplus copies of an object at one place in
  level 46 are gone.

China and Korea are based on this release and have these corrections as well.

## China

The levels are those of `eu`. The Chinese text is a sixth message file
(`msg_data_zh.bin`), and the Chinese pictures took the place of the Spanish
ones.

### Which console it runs on

The notice in this release reads that it is only for the iQue DS, the console
sold in China. The game shows it and stops if the console does not look like
one. Addresses in this section are those of `cn`.

At boot, main:0201ba0c

1. reads the console's settings from its firmware memory, through the ARM7
   (main:0201aaf4), instead of relying on the copy the console leaves in RAM.
   There are two copies of 256 bytes; the halfword at 0x20 of the memory says
   where;
2. checks them (main:0201acf0). Bit 6 of byte 0x1d of the firmware memory,
   unless the byte is 0xff, decides whether there are extended settings
   (main:0201aec0). They hold a second language number and a mask of the
   languages the console knows, and bit 6 of the mask is asked for if the
   region in the cartridge header (byte 0x1d there) is 0x80, China. If the
   console has no extended settings and the region is China, the settings are
   rejected: the copy in RAM, at 0x027ffc80, is filled with 0xff;
3. looks at the result (main:0201b9bc). Rejected settings lead to
   main:0201b774, which draws the notice and never returns; it only keeps
   changing the colour of the text;
4. otherwise shows a screen with approval numbers that no other release has
   (main:0201b138), and the game starts.

In an emulator with ordinary settings the RAM copy is valid at first, is
filled with 0xff within the first 60 frames, and the notice appears.

## Korea

- **No minigames:** the folder `MG` is gone, and with it the scene `MINIGAME`
  and the 30 object types of the minigames. This leaves 360 object types
  instead of 391, and most of the functions counted above as missing.
- **Playroom (level 50):** a Toad and the closet (`PL_CLOSET`) were removed.
- **Castle grounds (level 1):** the "?" block of layer 1 moved from the middle
  to one side, and an `ITEM_BLOCK` was added on the other.
- **Text:** a sixth message file (`msg_data_hn.bin`), with one message more
  than the others: it says that the saved data cannot be read. The Korean
  pictures took the place of the Spanish ones.
- **Language of the console:** the region in the cartridge header is 0x40, and
  the program has the same settings check as `cn` in a newer form
  (main:0201a5e8 in `kr`). For this region it asks for bit 7 of the mask
  (main:0201a7bc). If the console has it, its second language number counts;
  if not, nothing happens, and there is no notice in this release.
