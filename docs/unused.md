# Left over in the ROM

Things that are in the cartridge but cannot be reached in normal play, or not
without help. Addresses are those of the USA release. "Tested" means that it
was also seen in an emulator; everything else comes from reading the code and
from the data `tools/levels.py` extracts. The list grows; what is not certain
is marked.

## Stage select

The object type `TITLE` (class `dScTitle_c`, overlay 3) is a scene, but not
the title screen: that is `DSMT` in overlay 7. `TITLE` is a menu for choosing
a stage. (Tested.)

- **Top line:** the build date from the file `BUILDTIME`.
- **List:** 54 entries, table at ov003:020a7c50, 8 bytes each: pointer to a
  name and a number. The first 52 are the levels 0 to 51 in their order,
  followed by the entry of the versus mode and the one of the minigames.
- **Controls:** Up and Down move the cursor, and it wraps around. A, Start or
  a touch chooses (ov003:020a45f4).
- **What follows:** a level goes on to the scene `STAR_SELECT`, the versus
  entry to `ENTRY`, the minigame entry to `MINIGAME`.

Nothing opens it. A scene is requested through main:0202cfec, which stores the
type number in main:0209020c, and none of its callers passes the number of
`TITLE` (2). The scene at boot is `BOOT` or, for a console that received the
program by wireless download, `MULTIBOOT`; `BOOT` goes on to `DSMT` or
`ENTRY`.

When the emulator was made to open the menu at boot, the menu and the star
select worked, but the levels tried (0, 6 and 41) did not start: 0 and 6 ended
on the crash screen below, 41 stayed white. The reason is not known, and it
may be the emulator, so nothing should be concluded from it about the levels.

## Crash screen

When the program gives up, it turns interrupts off and stays in the loop at
main:02013e04. The picture freezes, but the loop still reads the buttons, and
a sequence brings up a blue screen with details (main:02013e28). (Tested.)

1. Hold exactly L, R, Left and A, then let go of everything.
2. Hold Down and B, then let go.
3. Hold Start and Select.

In steps 2 and 3 any other button starts the sequence again. The screen
(main:02014120) shows what the program was doing: build date, processor
registers, number and name of the stage, player, layer and room, the phase and
the object type that was being handled, the last file, interrupt registers and
the state of the two heaps.

On that screen, L, R, Start and Select restart the game. Select held while
pressing A, with Left, Right or Up, calls a method for one of three heaps
(main:0203a7a8), but this method is empty in both kinds of heap.

Two things lead there:

- **main:02019578**, called in 56 places where something went wrong that must
  not, such as memory running out.
- **main:0201a5d4**, a timer that runs out when the program does not reset it
  in time.

## Levels without a way in

No exit of any level leads to these, and no code asks for their numbers other
than the stage select. All releases have them.

| level | folder | what is there |
|---|---|---|
| 0 | `test_map` | 199 objects: blocks of many kinds, coins, goombas, stars, silver stars, switches, signs, caps, and 4 teleporters. It has a minimap of its own |
| 41 | `test_map_b` | ten `ONIMASU` (boxes that roll along a path), each with a path of its own |

Level 0 is the only one with the object types `CAP_BLOCK_M`, `CAP_BLOCK_W` and
`CAP_BLOCK_L`.

## Object types nobody creates

An object comes into being through main:02041174. For each of these types, no
level places it, and no call passes its number, also not through the tables or
variables some calls use:

| type | class | overlay | remark |
|---|---|---|---|
| `CT_MECHA02` | `daObjCtRotateBlock_c` | 65 | |
| `CT_MECHA07` | `daObjCtKaitendai_c` | 65 | |
| `CT_MECHA08A`, `CT_MECHA08B` | `daObjCtMecha08_c` | 65 | one class for both |
| `PEACH_PRINCESS` | `daPeach_c` | 85 | the princess in the opening and the ending is not this object |
| `WATER_SUIKOMI` | `daWater_Suikomi_c` | 26 | |
| `CAMERA_TAG` | `daCamTag_c` | 2 | |

The Korean release adds `PL_CLOSET`, because it removed the only one there
was (see [releases](releases.md)).

## "Trial version" on the title screen

The sprites of the title contain a label for a trial version in `us1`, `jp1`,
`eu`, `kr` and `cn`. The program makes a sprite for it, but the function that
draws the sprites skips this one (ov007:020a61d8 in `us1`, the same code in the
others). Only the kiosk demo has the call that draws it. The first releases,
`us` and `jp`, do not have the label.

## Steps of the title screen

The title screen is a machine of numbered steps in overlay 7. Steps 2 and 3
(ov007:020a88f4, empty, and ov007:020a88d0, which makes the title shrink) exist,
but no code was found that selects them.

## Variants of objects

Some objects read a parameter for which a second behaviour exists, but no level
and no code uses that value (the same in all releases):

- **Koopas and shells.** An odd parameter gives a koopa the red model and a red
  shell (ov062:0210e960); shells have the same switch (ov102:02142650). All
  koopas in the levels have the parameter 0. So `nokonoko_red.bmd` and
  `shell_red.bmd` are never loaded.
- **Rolling boxes on a path** (`ONIMASU`, ov092:02127300). The boxes in the
  desert use the ways 0 to 2, which are fixed lists of steps. Way 3 follows a
  path of the level; only the boxes of test level 41 have it.
- **Power flower** (`POWER_UP_ITEM`, ov002:020b04d8). With parameter 1, Mario
  would get what the feather gives him instead of being blown up.

## Free flight of the player

One state of the player (ov002:0210587c, functions ov002:020c1388 and
ov002:020c12ac) lets the character fly: the control pad for the direction, B up,
A down, X back to walking. The program asks in two places whether this state is
on, but nothing ever switches to it. Tested by putting it in place of another
state (r1 of ov002:020d9878) in front of the castle: it works as
described, and the ground still stops the way down.

## States of enemies

- **Bowser** (`daKpa_c`) has a table of numbered actions. Number 18
  (ov060:0210a5d0), which only waits for an animation to end, is never stored
  as the next action.
- **`daJango_c`** has a state in which it rises to its old height and goes back
  to circling (ov062:0211366c, functions 02110d88 and 02110d08). Nothing refers
  to this state.

## Credits

The cakes of the credits (`CreditsCake`) have stars that grow, fly to a place or
circle. There is a fourth motion, a spiral with three steps
(ov002:020ea448, table 02106454), whose number nothing sets.

## Files

For all of these the whole program was searched: numbers in calls, tables, file
handles and path strings.

25 files are mentioned nowhere (in `us`):

- `eyekun_l_dead.bca`, `eyekun_r_dead.bca`, `moray_turn.bca`
- `obj_door0_star5.bmd`, `power_up_item.bmd`, and four files of a red "?"
  switch, `hatena_red_switch`
- `d_2d_nintendo_logo_nsc.bin`, `d_2d_mg_bg_pause_ncl.bin`,
  `d_2d_battle_framework_course_select_U_nsc.bin`, and
  `d_2d_battle_upr_course_player_selsect_ncg.bin` with its twin in an archive
- ten pictures or tile maps for minimaps of the castle, the Bowser levels and
  Tiny-Huge Island
- the message file of the other language, `msg_data_jpn.bin`

22 more have a handle that is prepared at the start and never used, among them
`kuribo__low_model.bmd`, `b_mario_body.bmd`, `b_mario_head_cap.bmd`, `win.bca`,
`lose.bca`, `peach_wait.btp`, the `entry_wait` and `entry_reply` animations of
the characters, and `ct_mecha_obj08b.bmd`.

`peach_run`, `peach_wait`, `peach_walk`, `peach_jump`, `peach_jump_loop` and
`peach_jump_end` (`.bca`) belong to the object type `PEACH_PRINCESS`, which is
never created.

The textures `wario_eye_4` (both heads of Wario) and `peach_eye_3`, `5` and `6`
(`peach_low.bmd`) are in no material that is drawn and in no texture animation.

The other releases have the same files left over; `jp` and `jp1` have the other
language's versions of two of them, and `eu`, `cn` and `kr` have more (33, 34
and 73 that are mentioned nowhere).

## Messages

Numbers in the message file that no object, script, table or function asks for
(`us`), with what they are about:

| message | about |
|---|---|
| 0x5-0xb, 0x15 | parts of the ending speech, a version for Yoshi alone |
| 0x2c, 0x2f, 0x7c | three signs |
| 0xb3 | somebody afraid of a monster |
| 0xdb | what Big Boo says to Mario; the table has 0xeb instead |
| 0x164-0x166 | ghost voices, one calls Luigi |
| 0x175, 0x176 | Yoshi's controls |
| 0x18a | whether to save and go to the title |
| 0x194, 0x195 | finding a green and a yellow cap |
| 0x21e | a name for the star for 100 coins |
| 0x21f-0x223 | notices that a part of the castle has opened |
| 0x23c, 0x23e, 0x242, 0x243, 0x245, 0x248 | instructions for minigames, replaced by others |
| 0x2a7-0x2ae | wireless play |
| 0x2b5, 0x2b6 | touching to start, going back to the title |
| 0x2bb-0x2bd, 0x2c1-0x2c6 | versus mode |

More than 40 others are blank.

## Sound

Of the 83 sequences, number 69 (`NCS_BGM_VOCAL`) is never started. All music
goes through main:02011c98, and none of its callers can have this number.

## Minigames

- **`dScMgSound_c`:** there are thirteen ways for the notes to move (table
  ov006:0213b3c0), but a new note always gets the first one (ov006:02114dc8).
- **`dScMgSmartball_c`:** the game keeps separate counts for one to four lines
  filled by the same ball, but always counts a line as a single one
  (ov006:021087dc). The bonus for more never appears.

## Functions without a caller

- **main:0206b9ec and main:0206b9f4** look like cache operations, but use the
  instruction that reads the coprocessor instead of the one that writes it.
- **main:0206b9bc** switches the memory protection unit on or off.
- **itcm:01ffa440** converts an unsigned number to floating point.
- **main:0205e2c8, main:0206ba18 and main:0206f5ec** are empty.
- **Checks of the heaps:** slot 18 of `mHeap__Heap_t` is meant to say whether a
  heap is intact and slot 1c is called by the crash screen, but the first
  always returns 0 for the common kind of heap, and the second is empty.
