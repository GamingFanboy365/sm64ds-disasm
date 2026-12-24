# Level data

The program has 52 levels, numbered 0 to 51, and an overlay for each: level
`n` is overlay `8 + n` in every release. All of them load to the same address,
so one is in memory at a time. A level overlay holds the level's data and the
code of the actors that only this level needs.

`tools/levels.py` reads all of this. It finds the tables below by their shape
and by the code that uses them, so it works on every release. Addresses in
this file are those of the USA release (`us`), functions without a note are in
the static program, `ov002` is overlay 2. A field called `unknown_XX` is one
whose reader has not been found, XX being its offset.

All positions are s16 in whole world units, multiplied by 4096 when read.
Angles are s16, 65536 to a full turn.

## Tables outside the level overlays

| address | contents |
|---|---|
| 0x2073594 | 52 words: overlay of each level (read at 0x202cb54) |
| 0x208fdb0 | 52 pointers: header of each level |
| 0x2073664 | 7 bytes per level: which actor overlay to load into each of seven places |
| 0x20734d0 | 7 x 7 words: the overlays the bytes above choose from; choice 0 is none |
| 0x20731f0 | s8 per level: course, -1 for none (0x2013434) |
| 0x20732ec | u16 file ids of the sky models |
| 0x208c8d4 | archives: 20 bytes each with the first and last file id |
| 0x20b371c, ov000 | paths of all files, in the order of their file ids |
| 0x20a7c50, ov003 | pairs of a debug name and a level number |
| 0x21028b8, ov002 | functions for the 15 kinds of level records |
| 0x21028f4, ov002 | u16 per object id: the actor to create |
| 0x2102888, ov002 | u16 per door kind: the actor to create |
| 0x2102870, ov002 | u8 per door kind: a number passed to that actor |
| 0x208e450 | profile of each actor |
| 0x208ea6c | name of each actor, up to `END_OF` |

The loader of actor overlays (0x202cbf0) adds overlay 60 to levels 36, 38 and 40,
and overlays 98 and 102 to all others. In versus mode it adds nothing.

A **file id** is what the program calls a file. It is not the number in the
cartridge's file table. Below 0x8000 it is an index into the path table; from
0x8000 on it belongs to an archive and is `first + index in the archive`.

## Header

| offset | type | meaning |
|---|---|---|
| 0x00 | ptr | surface table (`formats-collision.md`) |
| 0x04 | ptr | record list of the whole level |
| 0x08 | u16 | file id of the model |
| 0x0a | u16 | file id of the collision file |
| 0x0c | u16 | file id of the minimap tiles, 0 for none |
| 0x0e | u16 | file id of the minimap palette, 0 for none |
| 0x10 | ptr | areas |
| 0x14 | u8 | number of areas |
| 0x15 | u8 | bit 0 is read by 0x2029e30; the rest is `unknown_15_high`, always 0 |
| 0x16 | s16 | scale of the minimap (0x2029880) |
| 0x18 | u32 | bits 4 to 8: sky model, 0 for none, else number + 1 (0x2029864). Bits 0 to 3 are 15 in every level and nothing was found that reads them |

## Areas, 12 bytes

A level is drawn and filled area by area; doors and room markers switch
between them. Most levels have one.

| offset | type | meaning |
|---|---|---|
| 0x00 | ptr | record list of the area, or 0 |
| 0x04 | ptr | texture animation, or 0 |
| 0x08 | s8 | minimap to show |
| 0x09 | 3 u8 | unknown; no reader found, the values differ from level to level |

## Record lists

A list is a u16 count, two bytes of padding and a pointer to 8-byte entries:

| offset | type | meaning |
|---|---|---|
| 0x00 | u8 | bits 0 to 4: kind of record; bits 5 to 7: layer |
| 0x01 | u8 | number of records |
| 0x02 | u16 | 0 |
| 0x04 | ptr | the records |

The dispatcher (ov002, 0x20f4138) skips an entry unless its layer is 0 or the
current layer (0x20972fc). In a course the layer follows the star that was
picked, which is how a level changes from star to star.

### Kind 0: objects, 16 bytes

u16 object id, 3 s16 position, 3 s16 rotation, u16 parameter. The meaning of
the parameter is up to the actor.

### Kind 1: entrances, 16 bytes

Like an object (the id is always 0, the player), but the last halfword is

| bits | meaning |
|---|---|
| 0-2 | area to start in |
| 3-6 | view to start with, 15 for none |
| 7-10 | how the player arrives |
| 11-15 | unknown, always 0 |

An entrance is chosen by its number in the list. With several players each
takes the next one, so the first four entrances of most levels belong
together.

### Kinds 2 and 3: path nodes and paths, 6 bytes each

A node is a position. A path is u16 first node, u8 number of nodes, then three
bytes: 0x03 is 255 everywhere. 0x04 is used by the camera: how far the player
may move before it follows, 255 for no limit. 0x05 has a flag in bit 7 for a
closed path, whose last node leads back to the first (0x2038edc); the bits
below are a height for the camera in units of 16. The program keeps only the address of the nodes
and ignores their number in the list entry, though it is right in every level.

### Kind 4: views, 14 bytes

u8 mode, u8 parameter, 3 s16 position, 3 s16 rotation. Surfaces and entrances
refer to views by number. The modes the camera tells apart are listed in the
code at 0x200c78c. The position of a mode 7 view is remembered by the camera
(0x200e2cc). Of the rotation only the middle angle has a known reader
(0x200cf54); the other two are 0 in every level.

### Kind 5: simple objects, 8 bytes

u16, 3 s16 position. Bits 0 to 8 are the object id and bits 9 to 15 the
parameter. Id 511 is no object: it says that above this height the minimap
with the number in the low four bits of the parameter is shown, 15 for none
(0x2029ec4). The tool lists these as `minimap_heights`.

### Kind 6: teleporters, 8 bytes

3 s16 position, u16 parameter; always actor 347. Bits 0 to 3 are the radius
and bits 4 to 7 the height, both as `(n + 1) * 64`; bits 12 to 15 are the
number of a teleport point (ov002, 0x20e2c90).

### Kind 7: teleport points, 8 bytes

3 s16 position, u16: bits 0 to 3 area, bits 4 to 7 direction in sixteenths of
a turn (ov002, 0x20bd6b4).

### Kind 8: fog, 8 bytes

u8 1 if on, 3 u8 colour, two u16 that 0x202b74c turns into the hardware's fog
density table (`density_near`, `density_far`). The unit of the two is not
known.

### Kind 9: doors, 12 bytes

3 s16 position, s16 direction, u16 parameter with the two areas in bits 8 to
11 and 12 to 15, u16 kind (bits 0 to 4). The kind selects actor and number
from the door tables.

### Kind 10: exits, 14 bytes

3 s16 position, 2 s16 angles (about x and y, negated when used), then

| offset | type | meaning |
|---|---|---|
| 0x0a | u8 | level to go to |
| 0x0b | u8 | entrance to use there |
| 0x0c | u8 | entrance to use when coming back to this level, 255 to leave it as it is |
| 0x0d | u8 | bits 0 to 3 width, bits 4 to 7 height, `(n + 1) * 100` |

Always actor 349.

### Kinds 11 and 12: minimaps, 2 bytes each

Per minimap the file id of its tile map (0x2029f6c) and an s16 zoom
(0x2029e70, 2560 without this record).

### Kind 13

The pointer is stored at 0x2097430 and never read. No level of any release
uses this kind.

### Kind 14: scripts, 4 bytes

A word with four bits per star number (0x2029e50). They pick the camera script
for the dance after a star, from a table at 0x20853c4.

## Texture animation

| offset | type | meaning |
|---|---|---|
| 0x00 | u32 | number of frames |
| 0x04 | ptr | scales, s32, 4096 = 1 |
| 0x08 | ptr | angles, s16 |
| 0x0c | ptr | movements, s32 |
| 0x10 | u16 | number of tracks |
| 0x14 | ptr | tracks, 28 bytes each |

A track is u16 0xffff (filled in with the number of the material when the
model is loaded), u16 0, a pointer to the name of the material, and five pairs
of u16 for scale s, scale t, rotation, movement s and movement t. The first of
a pair is 1 if the value never changes, the second is where the values start
in their array (0x2044ac4).

## Objects and actors

Level data uses object ids, 326 of them. The table in overlay 2 turns an
object id into an actor number. Doors, teleporters, exits and everything
spawned by code use actor numbers directly. Nothing checks an object id
against the size of the table; Europe and China have the next table right
behind it, which gives the size.

An actor's profile begins with a pointer to the function that creates it, a
u16 for its place in the update order and one for the draw order. Classes
derived from `dActor_c` continue with a word of flags and four words that look
like sizes and distances (`unknown_0c` to `unknown_18`). The place in the
update order equals the actor number in every release. The tool relies on
that: the profile pointer alone does not say which of the overlays at that
address it belongs to, but only one of them has the right number there.

Class names come from the type information in front of an actor's virtual
function table.

`overview.json` says which objects are in no level and which actors nothing
creates. For the second it follows the constants that reach the two functions
that create actors (0x2010d00, 0x2013dc4) and the one that picks the next
scene (0x202cfec). Calls whose number cannot be followed are listed, and so is
every place that loads the number of a doubtful actor, because one actor can
hand the number to another through a variable.
