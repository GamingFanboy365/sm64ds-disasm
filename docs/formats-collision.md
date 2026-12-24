# Collision files (.kcl)

What the level geometry is to the renderer, these files are to everything that
walks, falls or looks. There are 241 in the file system of every release and
a few more inside the `.narc` archives of the multiplayer stages. They are
LZ77 packed like other files. Everything is little endian.

`tools/collision.py` reads them. All addresses are those of the USA release
(`us`). Code from 0x1ff8000 on is copied to fast memory at start; the class is
called `dBgW_Kc` in the program's own type information.

## Units

| value | unit |
|---|---|
| vertex | s32, 1/64 world unit |
| normal | s16, 1/1024 |
| length of a triangle, thickness | s32, 1/65536 world unit |
| position in the level files | s16, 1 world unit |
| position in the program | s32, 1/4096 world unit |

The product of a vertex and a normal has the unit of the length, so the two
can be compared directly.

## Header, 0x38 bytes

| offset | type | meaning |
|---|---|---|
| 0x00 | u32 | offset of the vertices; always 0x38 |
| 0x04 | u32 | offset of the normals |
| 0x08 | u32 | offset of triangle number 0 (which does not exist, see below) |
| 0x0c | u32 | offset of the search tree |
| 0x10 | s32 | thickness: how far behind its face a triangle still pushes out |
| 0x14 | 3 s32 | smallest corner of the tree's box, 1/64 world unit |
| 0x20 | 3 u32 | masks for x, y, z: a cell coordinate with a masked bit is outside |
| 0x2c | u32 | coordinate shift that gives the top cell |
| 0x30 | u32 | shift of the y cell number in the index of a top cell |
| 0x34 | u32 | the same for z |

The first four words are turned into pointers when the file is loaded
(0x2037928).

## Triangles, 16 bytes

| offset | type | meaning |
|---|---|---|
| 0x00 | s32 | length |
| 0x04 | u16 | number of the vertex, corner 0 |
| 0x06 | u16 | normal of the face |
| 0x08 | u16 | normal of the side A |
| 0x0a | u16 | normal of the side B |
| 0x0c | u16 | normal of the side C |
| 0x0e | u16 | surface number |

Triangles count from 1, because 0 ends a list in the search tree. The header
points 16 bytes before the first one, into the normals (0x20378a8).

A triangle does not name its three corners. It is what is left of the face
plane inside three side planes, whose normals point outwards. A and B run
through corner 0; C is `length` away from it. A point `p`, relative to corner
0 and in the face plane, is inside if

    A.p <= 0,  B.p <= 0  and  C.p <= length

with a tolerance of 2 units on each (0x1ffb0fc).

To get the corners back, follow the two sides from corner 0 until they meet C:

    a = A x face        corner 1 = corner 0 + a * length / (a.C)
    b = face x B        corner 2 = corner 0 + b * length / (b.C)

Normals have only ten bits of fraction, so the calculated corners of two
neighbours differ, the more so the larger and sharper the triangles are. The
tool joins corners closer than a hundredth of the triangle's size (at least
0.5, at most 16 units), with the stored vertices first and small triangles
before large ones. The JSON says how far corners were moved. The OBJ is
therefore not exact to the last unit; the numbers in the file are.

A few triangles in four levels are so thin that a side is parallel to C. They
enclose no area; the tool lists them as `degenerate` and leaves them out.

## Search tree

The tree answers "which triangles may be near this point". To look up a point,
take it in 1/64 units, subtract the box corner and drop the six fraction bits.
If any coordinate hits its mask the point is outside. Otherwise, with `s` the
coordinate shift:

    index = (z >> s) << shift_z | (y >> s) << shift_y | (x >> s)

The word at that index, counted from the start of the tree, is

* positive: the offset of a block of eight words, from the start of the
  current block. The next lower bit of z, y and x picks one (z is bit 2 of the
  index, x is bit 0). Repeat.
* negative: without its top bit, the offset of a list, also from the start of
  the current block. The first halfword of a list is skipped. Triangle
  numbers follow, ended by 0. Many cells share a list.

The tool walks the whole tree and fails if an offset leaves the file, if a
list names a triangle that does not exist, if a triangle is in no list, or if
a triangle is missing from the list at its own centre. No file of any release
fails. The deepest tree has ten levels below the top, the longest list 22
triangles.

## Surface tables (CLPS)

The surface number in a triangle is an index into a table that is not in the
file. For a level it is the first thing its header points at
(`formats-levels.md`); an object brings its own with its code.

| offset | type | meaning |
|---|---|---|
| 0x00 | 4 bytes | `CLPS` |
| 0x04 | u16 | size of a record; the program takes only 8 |
| 0x06 | u16 | number of records |
| 0x08 | | records, then 0xff up to a multiple of 32 bytes |

Without a usable table every surface is 0x00000fc0, 0x000000ff (0x2036728).

A record is two words. The names below are what `tools/levels.py` calls the
fields:

| bits | name | reader | meaning |
|---|---|---|---|
| 0-4 | `sound` | 0x20363e0 | material; the player adds it to a sound number (0x20b65f4) |
| 5 | `flag_05` | 0x20363d4 | most queries skip it; its height is kept apart from the floor's |
| 6-11 | `view` | 0x20363c4 | view of the level to switch the camera to, 63 = none (0x200c78c) |
| 12-14 | `slope_class` | 0x20363b4 | used where the player tests for sliding (0x20b6f74) |
| 15-18 | `camera_mode` | 0x20363a4 | goes to the camera (0x200c318) |
| 19-23 | `behavior` | 0x2036394 | special ground; 11 moves along the path given below |
| 24 | `flag_24` | 0x2036388 | queries can ask to skip these (0x2037654) |
| 25 | `flag_25` | 0x203637c | the same |
| 26 | `flag_26` | 0x2036370 | the same |
| 27-31 | `unknown_27` | none found | 0 in every level |
| 32-39 | `path` | 0x20363ec | number of a path of the level, 255 = none |
| 40-63 | `unknown_40` | none found | 0 in every level |

What the single values of `sound`, `slope_class`, `camera_mode` and `behavior`
do is in `wiki/technical/Collision.wiki`. The unknown bits are printed so that a use
would show.
