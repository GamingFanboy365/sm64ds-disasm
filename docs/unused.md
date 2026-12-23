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

## Functions without a caller

- **main:0206b9ec and main:0206b9f4** look like cache operations, but use the
  instruction that reads the coprocessor instead of the one that writes it.
- **main:0206b9bc** switches the memory protection unit on or off.
- **itcm:01ffa440** converts an unsigned number to floating point.
- **main:0205e2c8, main:0206ba18 and main:0206f5ec** are empty.
