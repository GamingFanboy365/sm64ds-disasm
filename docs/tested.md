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

## Bosses

A hit "by the game's own test" means that a touch was written into the cylinder
of the boss and the game decided what follows from it.

| What | Result |
|---|---|
| Koopa, first two fights | one mine ends them, a key is left; eight mines each |
| Koopa, third fight | 3, 2, 1, 0 with three mines; five mines; leaves the last star |
| Koopa thrown past the edge | jumps back, no hit lost |
| Koopa touched | 2 segments |
| third arena, one hit left, tail taken | all ten pieces fall, 20 frames apart |
| `KURIKING`, hits by the game's own test | size 1, 1.67, 2.33; speed 0x50, 0x80, 0xd0; then a key |
| `KURIBO` he calls | 3, 6, 9 for Yoshi; 6 and 10 seen with Mario |
| `KURIKING` kicked by Mario while he stands | calls again, one mega mushroom |
| `BOSS_TERESA` in level 47 | three punches from behind; size 1, 0.85, 0.71; touch costs 3; leaves a key |
| the same, a jump on the head or a touch | no hit |
| `KING_DONKETU`, speed after a hit | 32 punch and ground pound, 45 kicks, 61 dive, each less 1 in the first frame |
| `KING_DONKETU` pushed over the edge | falls twice, totters the third time; after 91 frames he is back; a hit in that time ends it |
| `KING_DONKETU` touched | 0 segments |
| `BOMBKING` | three throws, then the star |
| `BOMBKING` thrown off the mountain | jumps back and scolds, no hit lost |
| `BOMBKING`, player far away | walks home, has all three hits again 202 frames later |
| `BATANKING` | three ground pounds, one each time it lies down, then the star; under it 3 segments |

## Rabbits, minigames and versus mode

| What | Result |
|---|---|
| shining rabbits, 39 stars | none of 60 |
| 40 stars, Mario and Yoshi | 61 and 35 of 900; expected 56 and 28 |
| 81 stars, Mario and Yoshi | 119 and 61 of 900; expected 113 and 56 |
| random numbers of the minigames | start at 1234, whenever the title is reached |
| menu of the minigames, no keys | two games open for Yoshi |
| versus, a step of the clock | 180 vertical blanks, 30 steps, 90 seconds |
| versus, damage and a fall from 3200 | cost nothing |
| versus, stars on the slide | all five there from the start |
| versus, item block | gives a feather |

## Ending and credits

| What | Result |
|---|---|
| nobody freed | Mario and Yoshi in the ending and on the cake |
| Luigi and Wario freed | all four there |
| credits | 20 places of 6.8 seconds, the same as in `wiki/Credits.wiki` |
| buttons and touches all the time | nothing is skipped; back at the title about 30 seconds after the last script begins |
| no button | the last picture stays, watched for over four minutes |
| save bits `0x204` | gone during the ending, back when it is left; the title then clears the file in memory |

## Other releases

| What | Result |
|---|---|
| `demo`, no input in the castle grounds | title after 120 seconds |
| `demo`, playing on | title after 600 seconds |
| `kr`, block of kind 8 on the roof | gives a life again and again |
