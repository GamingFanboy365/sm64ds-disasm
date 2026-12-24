# Slips in the program

Places where the code does something other than it was evidently meant to do.
Found while reading; addresses are those of the first USA release. None of them
has been tested by changing it, but some were watched, see [the tests](tested.md). Slips that a later release corrected are in
[the releases compared](releases.md).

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

## A lift that does not sink

`daLinelift2_c__execute` (ov091:02127668) has a value that grows while
somebody stands on the lift (+34c), and takes it off the height. At once it
writes back the height it had saved before (ov091:02127710 to 02127720), so the
sinking never shows.

## Who gets blown at

`daHyuhyu_c__stateWait` (ov091:02129478) starts to blow when the player is near
and an angle is small. The angle it tests is the direction to the player in the
level, not the difference from the way it faces, although it turns towards the
player just before. So on some sides of it the player is safe, whichever way it
looks.

## Hit points of the shark

`daShark_c__checkHits` (ov090:02128c70) tests points in front of the shark, at
its middle and behind it in turn. It turns them by an angle that is always 0
instead of its heading, so front and back point the same way in the level
wherever the shark swims.

## A check that never succeeds

`daIbl_c__stateFollowPath` (ov100:021375c0) stores 3 as the state of the
iron ball at the end of its path and then asks whether the state is 4.

## Letting go of the tail

`daKpaTail_c__stateHeld` (ov060:0210b1f4) has a part that lets go of the tail
when the player has not turned for 150 frames. It can only be reached if a
counter (+116) is zero, and then asks for the same counter not to be zero
(ov060:0210b29c and on). So the tail never slips away.
Only the first USA release has this; it is put right from `jp` on
(ov060:0210aa64 there).

The difference is hard to see. `daPly_c__swingBowser` throws Bowser after 120
frames without a direction in every release, and as long as a direction is held
the player normally goes on turning.

## The way home of the small penguin

`daPgBby_c__goHome` (ov072:02116264) puts a penguin that is out of sight back to
where it started, if it is far away for 900 frames or has fallen below -6144.
The comparison of the height is unsigned, so every height from 0 up counts as
fallen too, and there the distance and the time do not matter.

## Direction of a hit

`daKing_Donketu_c__emitHitEffect` (ov073:021149f4) places the effect of a hit on
the side of an actor it is given. All four calls give it the object that was
hit, not the one that hit it.

## Button named for the wall jump

Message 0x193 comes up when Yoshi wears the first cap of Mario before Mario is
free. In English it names the A button for the wall jump, twice.
`daPly_c__againstWall` (ov002:020c76d0) asks for action bit 2, the jump, which is
B in the standard controls. The French, German, Italian and Spanish texts of `eu`
name B. The Japanese, Chinese and Korean ones do not speak of a wall jump.

## Floors with the wrong sound

The collision map gives each surface a kind of ground for the footsteps
(`sound` in [formats-collision.md](formats-collision.md)). In two places it does
not fit the picture on the floor:

- `teresa_house`, the library: the boards are kind 5 (wood) in one part and kind
  0 in the rest. Steps on kind 0 use the instrument and note of rock.
- `castle_2f`, in front of the door for 50 stars: tiles with kind 1, which the
  carpets have. The same tiles behind the door have kind 4 (rock).
