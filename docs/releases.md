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

The company logo at boot is red in most releases, blue in `jp` and `jp1`, and
black in `kr`.

## Program

ARM9 functions, by `python3 tools/match.py A B`:

| | identical | changed | only in the first | only in the second |
|---|---:|---:|---:|---:|
| `us` to `jp` | 11040 | 321 | 28 | 35 |
| `us` to `us1` | 10954 | 404 | 31 | 42 |
| `jp` to `jp1` | 11199 | 192 | 5 | 11 |
| `us1` to `jp1` | 11289 | 108 | 3 | 5 |
| `us1` to `demo` | 11292 | 96 | 12 | 14 |
| `us1` to `eu` | 10834 | 544 | 22 | 35 |
| `eu` to `cn` | 11034 | 327 | 52 | 33 |
| `eu` to `kr` | 8116 | 971 | 2326 | 65 |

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

### Changes in the program

From `us` to `jp`, and in all later releases. Addresses are those of `us`, then
those of `jp`. Faults that the older code shows:

- **Coins that heal:** coins given directly, as by some beaten enemies, added
  their plain number to a health counted in units of 0x100, so they healed next
  to nothing (main:020104f0, 02010570).
- **Coin record of a course:** it was lost if the player chose not to save after
  a star (ov002:020e02b4, 020dfa3c).
- **Flattened player:** who had no health left, was squashed and then got health
  stayed flat (ov002:020bd158, 020bc76c).
- **The enemy that takes caps** (`daJango_c`) also took one from Yoshi, who wears
  none, and noted it as lost (ov062:02110a2c, 0211031c).
- **Tail of Bowser:** see [slips](bugs.md) (ov060:0210b1f4, 0210aa64).
- **Card minigame:** the cards could be dealt without any pair, and then the game
  waited forever; now they are dealt again (ov006:020f3444, 020f1de4). (Tested
  in `us` and `jp`, see [the tests](tested.md).)
- **Carrying and mouth:** several states of the player used what is held
  without asking whether it still exists (ov002:020c8014, 020c7728 and others).

- **Falling plank** (`daObjBk_Botaosi_c`): a mega player who kept touching it got
  the hit counted again and again, and such hits earn extra lives. Now only the
  first one counts (ov015:021069e0, 02106220).
- **Koopas:** one that landed after being spat out kept the last position from
  before it was swallowed (ov062:0210e64c, 0210deec).
- **Racing koopa:** whether it talks to Mario is noted when the talk begins.
  Before, the character was looked up again at the answer
  (ov062:0210fc70, 0210f540).

Changes in what happens:

- No jump out of the water if something is above the player (ov002:020c4d00,
  020c4390).
- Bouncing off an enemy starts the state of a new jump. Before, only the upward
  speed was set and the player stayed in the state he was in, for example a
  long jump or a fall (`daPly_c__bounce`, ov002:020cfb2c). In `us` the old state also
  goes on with its own gravity, so the bounce goes higher: from a fall 180 units
  against 80, from a long jump 380. (Tested, see [the tests](tested.md).)
- No bouncing off walls while flying with wings (ov002:020b88f0, 020b7dd4).
- A cap that was taken disappears after a set time at the latest
  (ov002:020ae1b0, 020ad67c).
- In the versus mode, a Yoshi who is beaten lets go of the player in his mouth
  (ov002:020bc59c, 020bbb00).

## Revision 1 and the demo

- **`jp` to `jp1`:** only three files changed: the build date, the pictures of
  the game over screen and the sound archive. The rest is in the program.
  Addresses are those of `jp`, then of `jp1`:
  - A "?" block with a star is made again when its place is loaded again. Before,
    it was ticked off as soon as the star came out (ov102:0213ea80, 0213fc2c).
  - An egg breaks on six kinds of large enemies; before, it lost what it carried
    and flew on (ov002:020e2c68, 020e3db4).
  - The time of a power flower stands still while it hangs on the tongue of
    Yoshi. Before, it could run out there (ov002:020af934, 020b0a08).
  - After a hard landing the player could slide although the fall had already
    knocked him out or worse (ov002:020d108c, 020d2194).
  - A flying carpet gets its speed back when it returns to its start
    (ov002:020e5aa0, 020e6c78).
  - A silver star that was lost comes back in the state it had, not standing
    still (ov002:020dd218, 020de348).
  - The second fight against Bowser: while he is free, only platforms are looked
    at for what he touches (ov060:02107720, 02108900).
  - The tongue catches nothing for a moment before fire is spat, and nobody can
    be talked to while the player grows (ov002:020cc98c, 020cda70; 020badb0,
    020bbe8c).
- **`jp1` to `us1`:** language and region. Everything above is in `us1` too. Only
  `jp1` and the releases after it check the table of overlays: when the program
  is given one from elsewhere, it must match a digest or the program ends
  (main:0205c8d4 in `jp1`).
- **`us1` to `demo`:** no file but the build date. The demo is all in the
  program. On the title screen (addresses of `demo`):
  - The buttons for the versus mode and the options do nothing. The routine for
    presses leaves out their numbers, 1 and 7 (ov007:020acebc).
  - A label "trial version" is drawn (ov007:020a5cd8). The picture for it is in
    every release but the first two, see [left over](unused.md).
  - When a visitor walks away from the picture that can be stretched and drawn
    on, the title comes back: after 7200 frames without input, or 36000 in all
    (ov007:020a6c24).

  Elsewhere:
  - Nothing is saved: the functions that write only report success
    (main:02013c30, 02013b54). Every save file is the same made-up one, with all
    stars of the first six courses and two of the seventh (main:02013c38).
  - The game goes back to the title after 120 seconds without input, or 600 in
    all (main:02023160).

## Europe

- **Languages:** English, French, German, Italian and Spanish, each with its
  own messages and pictures. The message files of the USA releases (Japanese
  and English) are gone.
- **Levels:** four small corrections. A block in level 7 is tilted by one
  degree, a crusher in level 27 moved by 15 units on two axes, a "?" block in
  level 33 by 50 units, and three surplus copies of an object at one place in
  level 46 are gone.

The program was corrected in many places. Addresses are those of `us1`, then
those of `eu`. Faults that the older code shows:

- **Coin record of a course:** when a 100-coin star was taken, the record was
  noted only after the message that offers to save (ov002:020e1c68). Saving
  there left the new record out of the file. Now it is noted when the star is
  taken (ov002:020e113c, 020e8ef0).
- **Goombas** that were knocked away dropped what they carried twice
  (ov084:021227ac, 0212b6ec).
- **Bullies** remember the last safe place they stood on. It was not set at
  first, and now begins at their home (ov064:0210df80, 02116ec0).

Changes in what happens:

- **Attack button with something in the hands:** always throws it. Before, the
  usual attack of the moment came first (ov002:020d6100, 020dde74).
- **Monkeys** cannot be picked up by a player who is metal, invisible or
  winged, nor be hit while they are being spat out (ov030:02108ce4, 02111bc4).
  A player who carries `MONKEY_THIEF` cannot take a power flower
  (ov002:020b1ae8, 020b979c).
- **Mega mushroom:** a player who walks before reaching the full size starts to
  grow again (ov002:020cc4a0, 020d4270).
- **Silver star taken while riding a shell:** the number of stars appears, as
  it does on foot (ov002:020e1864, 020e96a0).
- **Star for red coins:** its marker is ticked off when it is taken, not when it
  appears (ov002:020a9a44, 020b16c4).
- **Button combination 0x30c** (L, R, Start and Select): other buttons must not
  be held at the same time (main:0203aa10, 0203bc7c).
- **Wireless play:** a value of the connection settings changed from 0x12 to
  0x11 (main:0203d7cc, 0203ea5c).
- **Language:** taken from the console. Japanese or an unknown number gives
  English (ov007:020aec40, 020b6a84). A console that received the program from
  another one uses the language of the first player (main:0203db64, 0203ea5c in
  `eu`).
- **Walking under water** makes the player let go of a monkey he carries
  (ov002:020c538c, 020cd0d0).
- **Thrown player:** the check for walls starts from a point above the player
  who threw him, instead of a line of its own (ov002:020d3704, 020db54c).
- **Stars of the castle** on the pause screen: the line is centred and its three
  leading blanks are left out (main:0201e36c in `eu`).

China and Korea are based on this release and have these corrections as well.

## China

The levels are those of `eu`. The Chinese text is a sixth message file
(`msg_data_zh.bin`), and the Chinese pictures took the place of the Spanish
ones.

Whatever language the console has, the game uses Chinese (main:0201fec8 in
`eu`, 020211f0 in `cn`). Characters are 16 bits wide, and the game over screen
has 4 moving letters instead of 8 (ov003:020b0814, 020bb8f4). In the
minigame of ov006:02104d94 (0210e0d4) the word and the number of turns changed
places. Nothing was found that behaves differently in levels, objects or
enemies.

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
- **That `ITEM_BLOCK`** holds something no other release knows, kind 8: a life
  for every hit from below, without end (ov102:021476b4 and 02147938). Within
  500 units of it the camera moves back.
- **Rabbits:** the keys of the ordinary ones opened minigames, so only shining
  ones are left, and the one with a key of the castle. They appear from 40
  stars on, with a chance of 1 in 8, from 81 stars 1 in 4, and half of that for
  Yoshi: twice the chances of `eu`. A counter ends it at eight
  (ov085:0212a678).
- **Saved data that cannot be read:** `eu` starts with an empty file. This
  release tells it apart from damaged data, shows its extra message (0x2c7) at
  boot and stops for good (main:02005418, 02019220).
- **Second copy of the saved data:** a good one is written back over a bad first
  one (main:02040e94), and saving writes the second copy first
  (main:02041264).
- **Backlights:** the choice to switch them off is gone from the options of the
  title screen, the pause menu and the versus mode (ov007:020b36ac,
  main:02025ce8, ov075:021150f8).
- **Text:** a sixth message file (`msg_data_hn.bin`), with one message more
  than the others: it says that the saved data cannot be read. The Korean
  pictures took the place of the Spanish ones.
- **Language of the console:** the region in the cartridge header is 0x40, and
  the program has the same settings check as `cn` in a newer form
  (main:0201a5e8 in `kr`). For this region it asks for bit 7 of the mask
  (main:0201a7bc). If the console has it, its second language number counts;
  if not, nothing happens, and there is no notice in this release.
- **Settings and minigame records:** the block of saved data that all files
  shared is no longer read or written; only the save file is (main:020136a8).
- **Closed lid:** transfers to the screens that are still set up are stopped
  before the console sleeps (main:020197e8).
