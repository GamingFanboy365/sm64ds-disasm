# Slips in the program

Places where the code does something other than it was evidently meant to do.
Found while reading; addresses are those of the USA release. None of them has
been tested by changing it.

## Heading of an eel

`daMoray_c__create` (ov016:021077e0) wants to turn the eel towards the next
point of its path. For the kind of eel with the number 0 it fetches the first
two points of the path, but puts both in the same place, the position of the
eel. The second point overwrites the first, and the heading is taken from a
vector on the stack that was never written (stack offset 0x24).

## Table of times for Wiggler

`daHanachan_c__demoWait` (ov034:02107968) looks up how long Wiggler keeps a
direction, with the number of its lives as the index. The table at
ov034:0210997c has four bytes, for 0 to 3. With all four lives left the program
reads the byte behind it, which is the first letter of a string: 68 frames.

## Effect with another one's handler

A lasting particle effect has a record with its number and, 4 bytes on, its
own handler. `KeepEffectDf` (main:02022554) keeps the number at +774 of the
list but passes the handler at +76c, which belongs to the effect before it.

## Order of the clouds

`daObjKumo_c__execute` (ov039:021068c0) gives every cloud a polygon number by
its place in the order of distances. It measures them from +74 of the object to
+5c of the others. But +74 is the position as seen from the camera, and +5c the
position in the level, so the result is not the distance from anything.
