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
| Koopa, all eight mines gone | the one nearest to the player is back as soon as it is out of view |
| Koopa lands from a leap, first fight | 3 segments at 800 units, nothing at 900 |
| Koopa jumps, third fight | ring of fire, 1 segment |
| fireballs of the third Koopa, 16 and 8 tries | 1 to 3 with more than 4 segments, always 3 with 4 or fewer |
| `BATANKING` | three ground pounds, one each time it lies down, then the star; under it 3 segments |

## Rabbits, minigames and versus mode

| What | Result |
|---|---|
| shining rabbits, 39 stars | none of 60 |
| 40 stars, Mario and Yoshi | 61 and 35 of 900; expected 56 and 28 |
| 81 stars, Mario and Yoshi | 119 and 61 of 900; expected 113 and 56 |
| a rabbit sees the player | runs at 980 units, the one with the key of the castle at 740; stops at 1200 |
| the player 150 units above | the one with the key of the castle stays where it is, an ordinary one runs |
| rabbit caught by Yoshi, by Mario | talks, then leaves the key; its bit is set in the save data |
| random numbers of the minigames | start at 1234, whenever the title is reached |
| menu of the minigames, no keys | two games open for Yoshi |
| versus, a step of the clock | 180 vertical blanks, 30 steps, 90 seconds |
| versus, damage and a fall from 3200 | cost nothing |
| versus, stars on the slide | all five there from the start |
| versus, item block | gives a feather |

For the following a round with two or four players was started on one console, by
writing the number of players. Only the first one listened to the keys. Linked
consoles come after it.

| What | Result |
|---|---|
| start | green, red and yellow Yoshi seen, each at an entrance of its own |
| speed of a player who is hit | all 16 pairs as in the table of `wiki/technical/Versus_mode.wiki` |
| knocked down with two stars | one is lost |
| Wario knocked down | Yoshi again; the cap is gone 7 seconds later |
| the same in the adventure | the cap has a time of 4 seconds |
| hit by Mario, by Wario | up again after 42 and 128 frames |
| Wario throws, Wario swings | speed 48; 26, 33 and 47 with slow to fast turns |
| Yoshi's tongue at a Yoshi, at Mario | in the mouth for about 3 seconds, then one star is lost; nothing |
| crouching with him in the mouth | no egg |
| falling out of a course with three stars | back at the start with three stars |

## Linked consoles

Two and four emulated consoles were joined over an emulated radio link, and each
player pressed other keys. The download itself was not tried, because the program
of the console does it. What it leaves behind was written by hand: the host's
address and session on the guests, the list and number of guests on the host. The
guests then ran the scene of the host instead of `dScMB_c`, with archive 7 loaded
and the exchange paused as `dScMB_c` does it.

| What | Result |
|---|---|
| the versus button of the title | opens a host; nothing in that menu joins another console |
| two and four consoles | all find each other; everybody is told his own colour: green, red, blue, yellow |
| choosing the course | only the host can; the guest is shown "One moment please..." |
| two consoles, a whole round on the slide | 30 steps of the clock; places, speeds, states, stars and clock equal in all 2879 frames read on both |
| four consoles on the castle grounds | the same in 287 frames |
| result | the same on both; one is told that he wins, the other that he loses |
| one console switched off in the round | the other stands still and shows a message about 4 seconds later: the power must be turned off and on |
| a console that is not on the host's list | is sent away again |

## The 36 minigames

All were played with the stylus in `us`, with the places of cards and figures read
from memory. For late rounds the number of the round or of the wins was written
first. "Drawn" means that the function that draws was called many times. What was
wrong in the wiki has been corrected.

| Game | Result |
|---|---|
| Wanted! | 40 rounds: 10 seconds, +5 up to 50, -10; at most 110 faces |
| Loves Me...? | 24 flowers; 560 drawn ones with 8 to 15 petals, one in ten with 20 or 21 |
| Hide and Boo Seek | 22 rounds; 1, 2, 3, 2, 3, 4, 3, 5, 4, 2, 5, 4, 6, 4 and 8 Boos, then 4 to 6 |
| Puzzle Panel, Puzzle Panic | 28 and 22 rounds as in the tables; the touch for the solution does nothing |
| Boom Box | 13 rounds |
| Tox Box Shuffle | 20 rounds; two mistakes in different rounds do not end it, two in one round do |
| Which Wiggler? | 13 rounds; the third wrong touch makes all angry |
| Mix-a-Mug | 23 rounds; 6 coins in the middle, 3 at a side, a loss of 3 otherwise |
| Bob-omb Squad | 100 to 3200 points, then 3200 again; Lakitu begins his visits 14.5 to 18 seconds apart; a Bob-omb every 1.35 seconds at first, every 0.55 after 120 |
| Snowball Slaloms | finished in 17.5 and 36.1 seconds; held against a rock the ball stays at its first size |
| their five best times | ten times entered in each: the shortest is first, equal ones follow each other, one worse than all five is left out |
| Bingo Ball | 12 balls; 100, 500, 10000 and 2000 for each ball left |
| Slots Shot | 9 balls and one for each of 4 holes; 14 of 150 spins won |
| Coincentration, Intense Coincentration | 20 rounds; 40 coins, at most 3 in a block, and 16 coins, at most 6; two blocks of each row empty |
| Psyche Out! | 15 right guesses; a wrong one turned right 13 of 30 times without a clue, 0 of 12 with one |
| Lakitu Launch | two tubs in all six courses; the clock runs without a shot |
| Mario's Slides | 11 rounds; 400 drawn stages, no repeat |
| Bounce and Pounce, Bounce and Trounce | four rounds and 38 points; the third fall ends the game, the Marios come back until then |
| Sort or 'Splode | 40 on one side are counted and the game goes on; a fuse of 512 frames |
| Trampoline Time, Trampoline Terror | six Marios saved, five sets of rings cleared; the third fall ends Terror even with five Marios |
| Trampoline Time, change of the windows | the open one blinks for the last 60 frames, 10 on and 10 off; seen before four changes |
| short trampoline | 280 dots high from its middle, 170 from 10 dots beside it; 235 from there on a long one |
| Shuffle Shell | 1000, 500, 300 and 100 at 8, 24, 40 and 56 dots; 400 targets, no repeat |
| Connect the Characters | stages 8 and 9 have the same characters |
| Shell Smash | 9410 points in one game; shells of one's own count ten times |
| Memory Match, Memory Master | 18, 12, 6 and 25, 20, 15, 10, 5 coins; one coin is enough to play for the full prize |
| Pair-a-Gone | 36, 56 and 80 cards; a loss with 4 cards left costs 4 coins |
| Pair-a-Gone without any pair at the start (written into memory) | `us` neither ends the round nor takes a touch; watched for 55 seconds |
| the same, dealt by the game itself from two chosen random states | `us` waits forever, `jp` deals again and goes on; about 1 of 55000 deals of 36 cards has no pair (11 of 600000 computed) |
| Pair-a-Gone And On | 51 pairs; 20 cards come back when 20 are left |
| Picture Poker | all six prizes; 200 hands exchanged by Luigi as described |
| Mushroom Roulette | 12, 6, 3 and 2 coins; all 37 places for a coin |
| Mario Slot, Super Mario Slot | all prizes of the first; the reels of both |
| Lucky Stars | one to five stars; the right card has more in 1372 of 2500 deals |
| purse and wins | still there after a reset; an empty purse is filled up again, the wins are 0 then |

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
