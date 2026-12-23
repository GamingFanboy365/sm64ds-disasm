# Particle effects

Smoke, stars, splashes and sparks are numbered effects in a particle archive.
`tools/particles.py` finds the archives and writes the settings of every effect
as JSON and the textures as PNG. There are two:

- `data/DSMT/mdst_kira1_spa.bin`, for the title screen, with one effect;
- one inside the main program (main:02073be0 in `us`, the name of the output
  folder is its address in the other releases), with 321 effects and 46
  textures. It is used in all levels. `SpawnEffect` (main:020229a0) and the
  functions around it take the number of an effect.

The program could also read this second archive if it were LZ77 packed
(main:02022a48), but it is not.

Everything is little endian. "Factor" and lengths have 12 bits behind the
point; lengths are 1/8 of those of the levels. Addresses are those of `us`.

## Header, 0x20 bytes

| offset | type | meaning |
|---|---|---|
| 0x00 | char[8] | mark and version |
| 0x08 | u16 | number of effects |
| 0x0a | u16 | number of textures |
| 0x10 | u32 | bytes of all effects |
| 0x14 | u32 | bytes of all textures |
| 0x18 | u32 | offset of the first texture |

`ReadParticleFile` (main:02048254) goes through the file from 0x20 on: effects
one after the other, then the textures.

## Effect

0x38 bytes, then the parts whose flags are set, in the order of the table of
parts.

| offset | type | meaning |
|---|---|---|
| 0x00 | u32 | flags, see below |
| 0x04 | s32 | particles each time, a factor; the rest is kept for the next time |
| 0x08 | s32 | radius of the shape they start in |
| 0x0c | s16[3] | direction |
| 0x12 | u16 | colour |
| 0x14 | s32 | speed away from the centre |
| 0x18 | s32 | speed along the direction |
| 0x1c | s32 | size |
| 0x20 | s16 | width in relation to the height, a factor |
| 0x24 | s16[2] | lowest and highest turning speed |
| 0x28 | u16 | frames in which particles appear, 0 for no end |
| 0x2a | u16 | life of a particle in frames |
| 0x2c | u8[3] | how much size, life and speed vary |
| 0x30 | u8 | frames from one time to the next |
| 0x31 | u8 | opacity, up to 31 |
| 0x32 | u8 | speed kept from frame to frame: (n + 0x180) / 0x200 |
| 0x33 | u8 | texture |
| 0x34 | u8 | frames of a cycle, for changes that repeat |
| 0x37 | u8 | bits 0-1 and 2-3: the texture is laid 1, 2, 4 or 8 times across and down |

Bytes 0x22, 0x23, 0x2f, 0x35 and 0x36 are not read by the code that was
followed. Many hold what looks like left over memory.

| flag bits | meaning |
|---|---|
| 0-3 | where particles start: 0 point, 1 on a sphere, 2 on a circle, 3 evenly round a circle, 4 inside a sphere, 5 inside a circle |
| 4-5 | drawing: 0 facing the camera, 1 stretched along the way, 2 free in space |
| 6-7 | what the circle goes around: one of the axes, or 3 the direction |
| 8-11 | parts: scale, colours, opacities, textures |
| 12 | turns, with a random speed |
| 13 | starts at a random angle |
| 15 | particles follow the emitter |
| 16 | part: children |
| 24-29 | parts: acceleration, shaking, attraction, turning, plane, pulling |

Bits 14 and 17 to 23 were not found in use by the code that was followed.

## Parts

Points in time are 0 to 255 for the whole life, or for one cycle if the part
says so. `first`, `middle` and `last` mean: from the first to the middle value
until one point in time, then steady, then to the last from another point on.

| flag | bytes | content |
|---|---:|---|
| 8 | 12 | scale: s16 first, middle, last; u8 until, from; u16 bit 0 cycle |
| 9 | 12 | colours: u16 first, last; u8 until, main colour at, from; +8 bit 0 one of the three at random, bit 1 cycle, bit 2 blend |
| 10 | 8 | opacities: u16 with 5 bits each; u8 variation; +3 bit 0 cycle; u8 until, from |
| 11 | 12 | textures: 8 numbers; u8 how many; u8 time of each; +10 bit 0 one at random, bit 1 cycle |
| 16 | 20 | children, see below |
| 24 | 8 | acceleration: s16[3] |
| 25 | 8 | shaking: s16[3], u16 frames between |
| 26 | 16 | attraction: s32[3] point, s16 strength; changes the speed |
| 27 | 4 | turning: u16 angle, u16 axis |
| 28 | 8 | plane: s32 height, s16 bounce, u16 0 ends there, 1 bounces |
| 29 | 16 | pulling: s32[3] point, s16 strength; changes the place |

No effect in the ROM uses the plane.

Children are particles that come out of particles: u16 flags (bit 0 the forces
move them, 1 scaled, 2 fade, 3-4 angle and turning from the parent, 5 follow
the emitter, 6 own colour, 7-8 drawing), s16 random speed, s16 last scale, u16
life, u8 share of the speed (n + 1) / 256, u8 share of the size (n + 1) / 64,
u16 colour, u8 number, u8 start (n + 1) / 256 of the life of the parent, u8
frames between, u8 texture, u8 how often the texture is laid.

## Texture

A header of 0x20 bytes, the pixels, the palette.

| offset | type | meaning |
|---|---|---|
| 0x04 | u32 | bits 0-3 format, 4-7 and 8-11 width and height as 8 << n, 12-13 repeats, 14-15 mirrored, 16 colour 0 is clear |
| 0x08 | u32 | bytes of the pixels |
| 0x0c | u32 | offset of the palette |
| 0x10 | u32 | bytes of the palette |
| 0x1c | u32 | bytes of all this |

The formats are those of the 3D hardware, see [3D](formats-3d.md). Round shapes
are often stored as a quarter or a half and mirrored; `sheet.png` shows them
complete.
