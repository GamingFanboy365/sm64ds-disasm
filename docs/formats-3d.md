# 3D file formats

Models (`.bmd`), skeletal animations (`.bca`) and texture pattern animations
(`.btp`), as read by `tools/models.py`. All numbers are little-endian. "Offset"
means from the start of the (unpacked) file, 0 for "none". Most files are
stored packed, see `tools/lz77.py`; some lie inside `.narc` archives.

Addresses are those of the USA release (revision 0), ARM9 program. Statements
about the data hold for every file of all eight releases unless noted; fields
whose use was not found are called unknown.

Number formats: *fixed* is a signed word with 12 fraction bits (4096 = 1.0).
An *angle* is a halfword of which only the low 12 bits count, 4096 being a
full turn.

## Using the extractor

    python3 tools/models.py roms/us.nds
    python3 tools/models.py roms/us.nds --only koopa_model --preview-size 512

The result goes to `build/assets/<release>/models/`, one folder per model:

| File | Contents |
|---|---|
| `<name>.obj`, `<name>.mtl` | the model in its rest pose; vertex colours follow the position in `v` lines |
| `textures/*.png` | every texture with the palette(s) it is used with |
| `model.json` | bones, materials, textures, palettes, oddities ("notes") |
| `preview.png` | a picture, drawn by `tools/render.py` |
| `with_<head>.png` | playable characters only: the body with that head |

Mario, Luigi, Wario and Yoshi are stored as a body without a head
(`mario_model.bmd`) and separate heads (`mario_head_cap.bmd`,
`mario_head_nocap.bmd` ...). The body has an empty bone, `face_1`, where the
head goes, so its own preview shows it headless. The `with_` pictures put each
head on that bone. `luigi_head_cap.bmd` refers to a texture full of holes by
default; `L_tx_headtrans.btp` changes between that and the solid one, which the
`with_` picture uses.

MTL cannot say everything the hardware can. A mirrored texture is written a
second time, unfolded (`.mirror_s`, `.mirror_t`, `.mirror_st`), and used in
that form. "Clamp in one direction only" becomes a comment. Reflection maps get
fixed coordinates as seen from the front.

The light in the previews is the tool's own and follows the camera. The camera is parallel, 30 degrees
to the side and 25 above; it moves to another side if a model shows (nearly)
nothing there, because some have no back.

The file of the Goomba (`kuribo_model.bmd`) gives its only material a light
blue diffuse colour, which is never seen: a material animation in the program
(ov084:02125dfc, bound in `daKrb_c__create`) makes it white. The extractor does
the same; `diffuse_in_file` in `model.json` keeps the colour of the file.

The program prints a line for every file that fails, and a summary; the exit
code is 0 only if nothing failed.

## Model (`.bmd`)

`0x020446D8` turns the offsets into addresses, `0x020443AC` fills the working
copies of materials and bones.

### Header, 0x3C bytes

| At | Type | Meaning |
|---|---|---|
| 0x00 | word | scale: positions in display lists are multiplied by 1 << this. The code reads the low byte |
| 0x04 | word, offset | bones: count, first record |
| 0x0C | word, offset | display lists |
| 0x14 | word, offset | textures |
| 0x1C | word, offset | palettes |
| 0x24 | word, offset | materials |
| 0x2C | offset | matrix table: halfwords, each a bone number |
| 0x30 | word, offset | blended matrices, see below; 0 in every file |
| 0x38 | offset | end of the part that has to stay in main memory |

Everything from 0x38 on is texture and palette data. Once that has been copied
to video memory the game shrinks the block to this size (`0x02016F3C`).

### Bone, 0x40 bytes

| At | Type | Meaning |
|---|---|---|
| 0x00 | word | its own number |
| 0x04 | offset | name |
| 0x08 | signed half | parent, relative to this bone (0: none) |
| 0x0A | signed half | first child, relative (0: none) |
| 0x0C | signed half | next sibling, relative (0: none) |
| 0x0E | half | always 0 |
| 0x10 | 3 fixed | scale |
| 0x1C | 3 angles | rotation around x, y, z |
| 0x22 | half | always 0 |
| 0x24 | 3 fixed | position |
| 0x30 | word | number of things to draw; the code reads a halfword |
| 0x34 | offset | that many bytes: material numbers |
| 0x38 | offset | that many bytes: display list numbers |
| 0x3C | word | flags |

With points as row vectors, a bone's matrix is scale x turn around x x turn
around y x turn around z x move (`0x02046310`), followed by the matrix of the
parent.

Flag bit 0: the bone always faces the camera (`0x020424A4` picks another drawing
routine, `0x02042610`). Its position is kept and its direction on the screen,
but not its scale. Flag bit 2 is set on bones that draw nothing themselves;
most of them move vertices of another bone's display lists. The drawing routine
does not look at it; whether anything else does is unknown.

### Display list

A record is a count, which is 1 in every file, and an offset to that many of:

| At | Type | Meaning |
|---|---|---|
| 0x00 | word | number of matrix slots |
| 0x04 | offset | one byte per slot, an index into the matrix table; the code skips 0xFF, which no file has |
| 0x08 | word | size of the commands in bytes |
| 0x0C | offset | geometry commands |

Before drawing, the game puts the matrix of the bone (times the header's scale)
into the hardware's matrix memory under the number of the slot (`0x02042968`).
The commands then switch between them, so one list can span several bones.

The commands are packed as the hardware expects them: a word with four command
numbers, lowest byte first, followed by the parameters of all four. Only these
occur:

| Command | Parameters | Effect |
|---|---|---|
| 0x00 | - | nothing |
| 0x14 | slot | use the matrix in this slot |
| 0x20 | colour | set the vertex colour |
| 0x21 | 3 x 10 bits, 9 of them fraction | normal; the colour now comes from the lights |
| 0x22 | 2 halves, 4 fraction bits | texture coordinate in texels |
| 0x23 | x, y, z as halves (2 words) | vertex, 12 fraction bits |
| 0x24 | 3 x 10 bits | vertex, 6 fraction bits |
| 0x25, 0x26, 0x27 | 2 halves | vertex: new x and y, x and z, or y and z; the third stays |
| 0x28 | 3 x 10 bits | vertex: difference to the last one, in units of 1/4096 |
| 0x30 | diffuse and ambient colour | as in the material; bit 15 also sets the vertex colour |
| 0x40 | kind | begin: 0 triangles, 1 quads, 2 triangle strip, 3 quad strip |
| 0x41 | - | end |

### Texture, 0x14 bytes

| At | Type | Meaning |
|---|---|---|
| 0x00 | offset | name |
| 0x04 | offset | data |
| 0x08 | word | size of the data (for format 5 without the palette information) |
| 0x0C | 2 halves | width, height |
| 0x10 | word | hardware texture parameters |

Of the parameters, bits 20-22 and 23-25 give width and height as 8 << n, bits
26-28 the format, bit 29 says that colour 0 is transparent. The others are 0 in
the file; the game enters the address (`0x020439BC`).

| Format | Bits per texel | Contents |
|---|---|---|
| 1 | 8 | 5 bits colour, 3 bits opacity |
| 2 | 2 | 4 colours |
| 3 | 4 | 16 colours |
| 4 | 8 | 256 colours |
| 5 | 2 + 1 | 4x4 blocks |
| 6 | 8 | 3 bits colour, 5 bits opacity |
| 7 | 16 | the colour itself; bit 15 set: opaque |

Texels run from the low bits to the high ones, rows from top to bottom.

Format 5 has a word of 16 two-bit texels per 4x4 block, then, after all of
them, a halfword per block. Its low 14 bits select the block's first colour in
steps of two colours, bits 14-15 what the texel values mean:

| Bits 14-15 | 0 | 1 | 2 | 3 |
|---|---|---|---|---|
| 0 | colour 0 | colour 1 | colour 2 | transparent |
| 1 | colour 0 | colour 1 | (colour 0 + colour 1) / 2 | transparent |
| 2 | colour 0 | colour 1 | colour 2 | colour 3 |
| 3 | colour 0 | colour 1 | (5 x colour 0 + 3 x colour 1) / 8 | (3 x colour 0 + 5 x colour 1) / 8 |

### Palette, 0x10 bytes

Offset of the name, offset of the colours, size in bytes, and a word that is
0xFFFFFFFF in the file and gets the address in video memory (`0x020439BC`). A
colour is a halfword with 5 bits each of red (lowest), green and blue.

The game stacks palettes of more than 8 bytes from the top of palette memory
downwards, rounding sizes up to 16. A texture that asks for colours behind the
end of its palette therefore sees the palette loaded before it. That happens
in one model: in `castle_1f_all.bmd`, one material (`mat_renga_a_6`) combines
the texture `renga` with the palette `renga` instead of `renga_pl`, which the
other four materials with this texture use. The
extractor reproduces what the game would show and says so.

### Material, 0x30 bytes

| At | Type | Meaning |
|---|---|---|
| 0x00 | offset | name |
| 0x04 | signed word | texture number, -1 for none |
| 0x08 | signed word | palette number, -1 for none |
| 0x0C | 2 fixed | texture scale |
| 0x14 | angle | texture rotation |
| 0x16 | half | always 0 |
| 0x18 | 2 fixed | texture movement |
| 0x20 | word | texture parameters, combined with those of the texture |
| 0x24 | word | hardware polygon attributes |
| 0x28 | word | diffuse colour, bit 15: it is also the first vertex colour (set everywhere); from bit 16 the ambient colour |
| 0x2C | word | specular colour; from bit 16 the emission colour |

The texture parameters hold: bits 16 and 17 repeat in s and t, 18 and 19 mirror
every other repetition, 30-31 where texture coordinates come from. That last
field decides what scale, rotation and movement mean (`0x02042C0C`):

* 0: coordinates are used as they are, the other fields are ignored.
* 1: scale, then rotate about the middle of the texture, then move. The movement
  is in texture sizes and also multiplied by the scale.
* 2: reflection map. The normal, as seen by the camera, times half the texture
  size, plus the movement, now in texels. Usually the movement is the middle of
  the texture.
* 3: the code sets up nothing. No file uses it.

Polygon attributes: bits 0-3 enable the lights, 4-5 are the drawing mode (0
everywhere), 6 shows back faces, 7 front faces, 16-20 the opacity, 24-29 the
polygon number. Bit 31 means nothing to the hardware; the game skips drawing a
material whose working copy has it set (`0x020424A4`). No file sets it.

### Blended matrices

The code can compute extra matrices as weighted sums of bone matrices, for
smooth joints (`0x02042EA0`). The record that header field 0x34 points to has
four offsets: weights (bytes, 256 = 1.0), bone numbers (halves), per matrix a
count and a first index (halves), and room for the inverse rest pose, which the
game computes when it loads the file (`0x02042FD8`). None of the known
files has any, so this comes from the code alone.

## Skeletal animation (`.bca`)

Read by `0x02043558`; `0x02044A88` turns the offsets into addresses.

| At | Type | Meaning |
|---|---|---|
| 0x00 | half | number of bones |
| 0x02 | half | number of frames |
| 0x04 | word | 0 or 1; unknown. The routines above do not read it. By the file names, 1 mostly goes with motions that repeat |
| 0x08 | offset | scales, fixed |
| 0x0C | offset | angles, halfwords |
| 0x10 | offset | positions, fixed |
| 0x14 | offset | per bone nine curves: scale x, y, z, rotation x, y, z, position x, y, z |

A curve is 4 bytes: *shift* (0, 1 or 2), *moves* (0 or 1), and a halfword, the
index of its first key in the array of its kind. The values replace those of
the bone with the same number.

* Not moving: one key.
* Shift 0: one key per frame.
* Otherwise one key per 1 << shift frames. In between, the value is
  interpolated; angles go the short way round. Behind the last full step
  (`last = (frames - 1) >> shift << shift`) every frame has its own key again, so
  frame *f* there is key number `(f >> shift) + f - last`.

If no scale curve of a bone moves or has an index other than 0, the game takes
1.0 for all three without looking (`0x020435E0`). Two files store something
else there, `opening_star.bca` (about 0.7) and `opening_star_short.bca` (2.0), so
these scales have no effect; the JSON file marks them with `scale_ignored`.

The JSON file has `frames`, `unknown_4` and per bone `scale`, `rotation` and
`position`, each with `x`, `y`, `z`: `moves`, `shift` and `keys`. Scales and
positions are converted to plain numbers, angles are left at 4096 per turn.
`sample()` in `tools/models.py` evaluates a curve.

## Texture pattern animation (`.btp`)

Exchanges texture and palette of materials, for blinking eyes and the like.
`0x02044E2C` looks up the names in the model, `0x02044C98` applies a frame.

| At | Type | Meaning |
|---|---|---|
| 0x00 | half | number of frames |
| 0x02 | half | number of textures |
| 0x04 | offset | texture names |
| 0x08 | half | number of palettes |
| 0x0A | half | always 0 |
| 0x0C | offset | palette names |
| 0x10 | offset | halfwords: first frame of each key |
| 0x14 | offset | halfwords: texture of each key |
| 0x18 | offset | halfwords: palette of each key, 0xFFFF for none |
| 0x1C | half | number of materials |
| 0x1E | half | always 0 |
| 0x20 | offset | material records |

A name record is a halfword 0xFFFF that receives the number in the model, a
halfword 0, and the offset of the name. A material record (12 bytes) starts
with the same three fields, followed by two halfwords, the number of its keys
and the index of the first one. A key holds until the next one begins; keys
and frames count from 0.

The JSON file has `frames`, `textures`, `palettes` and `materials`, each of
these with its name and its `keys`: `frame`, `texture`, `palette`.

Textures that no material mentions usually belong to such an animation. The
extractor takes their palettes from the `.btp` files, or else from the palette
that has the texture's name, with or without `_pl`.

## Archive (`.narc`)

Header: "NARC", byte order mark, version, file size, header size (at 0x0C) and
number of sections (0x0E). A section starts with four letters and its size:
"BTAF" has a count at 8 and start and end of each file at 0x0C,
"BTNF" a name table built like that of the cartridge, "GMIF" the contents; the
starts count from the first byte behind the latter's section header.
