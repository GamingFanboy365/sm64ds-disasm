# Sound

Music, effects and voices are in one archive, `data/sound_data.sdat`, in the
format of the console's standard sound library. `tools/sound.py` takes it
apart:

    python3 tools/sound.py roms/us.nds
    python3 tools/sound.py roms/us.nds --only BGM_TITLE

It writes to `build/assets/<release>/sound/`:

| path | contents |
|---|---|
| `sequences/` | the music as MIDI |
| `effects/<archive>/` | effects and voices as MIDI, with their number |
| `waves/<archive>/` | samples as WAV, loops in the `smpl` chunk |
| `banks/` | instruments as JSON |
| `archive.json` | every entry with its settings, and what nothing refers to |

All names are in the archive itself. Everything is little endian. Addresses
are those of the USA release (`us`).

## Archive

The header has the magic `SDAT`, at 0x0c its own size and the number of
blocks, and from 0x10 an offset and a size for each of four blocks:

| block | contents |
|---|---|
| `SYMB` | names |
| `INFO` | settings |
| `FAT ` | u32 count at 8, then offset, size and 8 zero bytes for each file |
| `FILE` | the files |

`SYMB` and `INFO` have eight u32 offsets at 8, one for each kind of entry, to
a table: u32 count and an offset for each entry, 0 for an unused number.
Offsets count from the start of the block. For sequence archives `SYMB` has
two offsets per entry: the name and a table of the names inside.

| kind | record in `INFO` | entries used |
|---|---|---|
| 0 sequence | u16 file, u16 unknown, u16 bank, u8 volume, u8 channel priority, u8 player priority, u8 player | 83 |
| 1 sequence archive | u32 file | 5 |
| 2 bank | u32 file, 4 u16 wave archives, 0xffff for none | 124 |
| 3 wave archive | u32 file; the top byte would be flags and is 0 | 89 |
| 4 player | u8 sequences at once, 3 unknown bytes, u32 heap | 25 |
| 5 group | u32 count, then for each u8 kind, u8 what to load with it, u16 0, u32 number | 56 |
| 6 stream player | | 0 |
| 7 stream | | 0 |

In a group the kinds are numbered 0 sequence, 1 bank, 2 wave archive,
3 sequence archive. There are no streams in any known release, and the tool
reports an error if it finds one.

Each file has a 16-byte header (magic, 0xfeff, version, size, header size,
number of blocks) and one block, `DATA`. Offsets inside count from the start
of the file.

## Sequences

`SSEQ`: u32 offset of the commands at 0x18. `SSAR`, an archive of sequences:
u32 offset of the commands at 0x18, u32 count at 0x1c, and 12 bytes for each:
u32 offset in the commands (0xffffffff for an unused number), u16 bank, u8
volume, u8 channel priority, u8 player priority, u8 player, 2 zero bytes.

There are 48 ticks to a quarter note. A command below 0x80 is a note: the key,
u8 velocity, length. Other commands:

| code | operands | meaning | in the MIDI file |
|---|---|---|---|
| 0x80 | length | wait | |
| 0x81 | length | instrument, and bank above bit 7 | program change |
| 0x93 | u8, u24 | start a track | a track of its own |
| 0x94 | u24 | jump | markers `loopStart`, `loopEnd` if it goes back |
| 0x95, 0xfd | u24, - | call, return | |
| 0xa0 | command, 2 s16 | the command with a random last operand | middle value |
| 0xa1 | command, u8 | the command with a variable as last operand | |
| 0xa2 | command | only if the last comparison was true | |
| 0xb0 - 0xb6 | u8, s16 | set variable: =, +, -, *, /, shift, random | |
| 0xb8 - 0xbd | u8, s16 | compare variable: ==, >=, >, <=, <, != | |
| 0xc0, 0xc1, 0xd5 | u8 | pan, volume, expression | controllers 10, 7, 11 |
| 0xc3 | s8 | transpose | in the notes |
| 0xc4, 0xc5 | s8, u8 | pitch bend, its range | pitch bend, RPN 0 |
| 0xc7 | u8 | whether a note also waits for its length | |
| 0xca, 0xce, 0xcf | u8 | modulation, portamento, its time | controllers 1, 65, 5 |
| 0xd4, 0xfc | u8, - | repeat, 0 for ever; end of the part to repeat | written out, or markers |
| 0xe1 | u16 | beats per minute | tempo |
| 0xfe | u16 | tracks that will be used | |
| 0xff | | end of the track | |
| 0xc2, 0xc6, 0xc8, 0xc9, 0xcb - 0xcd, 0xd0 - 0xd3, 0xe0, 0xe3 | | master volume, priority, tie, portamento key, modulation settings, envelope, sweep | text event |

Lengths have seven bits per byte, the highest first, with bit 7 set in all but
the last. A note of length 0 sounds as long as its sample; the MIDI file ends
it with the track.

Two effects start a track a second time while the sequence runs. The tool
writes both and says so in `archive.json`. Track numbers are used as MIDI
channels, so a program that plays the files with a drum kit on channel 10 will
do so with track 9. Variables are -1 until something sets them. The game sets
some of them while it plays, which a MIDI file cannot show.

## Banks

`SBNK`: u32 count at 0x38, then u32 for each instrument: u8 kind, u24 offset.

| kind | contents |
|---|---|
| 0 | none |
| 1, 2, 3 | one sound: sample, square wave, noise |
| 16 | u8 lowest and u8 highest key, then for each key u16 kind and a sound |
| 17 | 8 u8 highest keys of ranges, 0 for unused, then for each range u16 kind and a sound |

A sound is u16 sample (or duty of the square wave), u16 which of the four wave
archives of the bank, and six bytes: key at which the sample has its own
pitch, attack, decay, sustain, release, pan.

Some banks name samples of a wave archive they do not have. `archive.json`
lists them. Banks share one file with different wave archives, so that only a
part of the instruments can sound.

## Samples

`SWAR`: u32 count at 0x38, then the offset of each sample.

| offset | type | meaning |
|---|---|---|
| 0x00 | u8 | 0 signed 8 bits, 1 signed 16 bits, 2 IMA-ADPCM |
| 0x01 | u8 | 1 if it loops |
| 0x02 | u16 | samples per second |
| 0x04 | u16 | 16756991 divided by that, nearly: the hardware timer |
| 0x06 | u16 | start of the loop in words |
| 0x08 | u32 | words from there to the end |

800 of the 801 samples are IMA-ADPCM and one has 16 bits. ADPCM data starts
with a word that has the first value (s16) and the step number; the low half
of a byte comes first. The start of a loop counts that word, so loops begin at
`(start - 1) * 8`. Values stop at -32767, not at -32768.

## How the game uses it

| address | what |
|---|---|
| 0x2013298 | opens the archive and loads group 0 |
| 0x20133b4 | loads a group |
| 0x2011ed8 | changes to a group and an effect bank |
| 0x20130e8 | starts the music with a given sequence number |
| 0x2012aa4 | plays a sequence over the music, with a fade |
| 0x2012a80 | starts the music of a boss |
| 0x2012f14 | fades the music out |
| 0x20121f4 | starts an effect from one of the five sequence archives |
| 0x2073434 | 3 bytes per level: group, effect bank, sequence (-1 for none) |
| 0x20bc3d8, ov005 | 52 bytes for each of 36 mini-games; the sequence is the word at 0x28 |

Nearly all effects of the archive `SCENE` name bank 4, which does not exist. The
effect bank of the level takes its place.

Not found: anything that plays `NCS_BGM_VOCAL` (69). It is the same file as
`NCS_BGM_MINIVOCAL`, which mini-games do play, with another bank.

## Differences between the releases

The archive has the same size, entries and names everywhere. There are three
versions: the first USA release, the first Japan release, and all others. The
music and the samples are identical. The timer effects, some volumes and
priorities, and two instruments of effect banks differ.
