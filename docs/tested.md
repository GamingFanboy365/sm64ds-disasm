# Tried in the running game

Most of what these documents say comes from reading the program. The points below
were also watched in an emulator, by reading the memory of the running game. The
levels were opened with the [stage select](unused.md), some situations were set up
by moving the player or by calling a function of the game. Releases are `us` where
no other is named. Heights are in units, 30 frames are a second.

## Player

| What | Result |
|---|---|
| top speed on level ground | 36, 32, 30, 32 for Mario, Luigi, Wario, Yoshi |
| start after holding the run button | none after 25 frames; after 40 frames 1.2 times the top speed for about a second |
| long jump | 1.5 times the speed: 54, 48, 45, 48 |
| standing jump, button held | 242, 242, 158, 230; Yoshi with flutter 372 |
| backflip | 547, 834, 547, 547 |
| speed of a stroke in water | 16, 24, 10.4, 14.4 |
| wall jump | Mario with B; not with A, and Luigi just falls |
| fall from 1100, 1200, 2900, 3100 | costs 0, 2, 2, 4 segments, the same for all four |
| dive from 1600 | costs nothing |
| the same fall without the own cap | 3 segments in place of 2 |
| standing still | asleep on the feet after 30 seconds, sits down after 90 |
| under water | 1 segment every 8 seconds; at the surface 1 back every half second |
| left alone in water | rises from 480 units, sinks from 380 (the surface is at 920) |
| ground pounds on a sign | two, Wario one |
| metal, fire | 600 frames |
| balloon, invisible, wings | 600, 600 and 1800 frames; the model blinks in the last 62 |
| Luigi, invisible, in lava | hurt like any other |

## Coins and enemies

| What | Result |
|---|---|
| coins given directly, health 0x200 | `us` 0x201, `jp` 0x300 |
| 500 coins | the counter stops at 255 |
| falling on a Goomba | `us` stays in the long jump, backflip or fall; `jp` changes to the jump |
| tail of Bowser, no direction pressed | thrown after the same time in `us` and `jp` |
| tail of Bowser, a direction held | still held after 27 seconds in both |
| snowman of kind 2, level 19 | wears a cap only when the own cap is lost |

## Other releases

| What | Result |
|---|---|
| `demo`, no input in the castle grounds | title after 120 seconds |
| `demo`, playing on | title after 600 seconds |
| `kr`, block of kind 8 on the roof | gives a life again and again |
