# 2D graphics

Everything flat: backgrounds, sprites, fonts, minimaps, the title screen and
the icon of the cartridge. `tools/graphics2d.py` turns all of it into PNG
files:

    python3 tools/graphics2d.py roms/us.nds
    python3 tools/graphics2d.py roms/us.nds --only menu

It writes to `build/assets/<release>/2d/`. `manifest.json` lists every picture
with the files it was made from, each followed by `@` and the first tile
number or palette row it was put at. Addresses in this file are those of the
USA release (`us`).

| folder | contents |
|---|---|
| `tiles/` | every tile set, 32 tiles to a row |
| `palettes/` | every palette, 16 colours to a row |
| `screens/` | background screens put together |
| `minimaps/` | the maps of the levels |
| `sprites/` | sprites put together, alone and as one overview per sheet |
| `authored/` | title screen and file menu (overlay 7) |
| `fonts/` | glyph sheets |
| `banner/` | icon and titles of the cartridge |

## Files

The ending of the name says what a file is. The files are in
`data/2D_cad`, `MG` (mini-games) and inside the `.narc` archives in `ARCHIVE`.

| ending | contents |
|---|---|
| `_ncg.bin` | tiles |
| `_ncl.bin` | palette |
| `_nsc.bin` | screen |
| `_icg.bin`, `_icl.bin`, `_NN_isc.bin` | the same three for minimaps |

A file has no header of its own. It is packed with the `LZ77` magic, or a bare
stream in the format of the BIOS, or stored plain; the tool looks which one.
The exceptions are the files named `title_demo` and `file_menu` in some
releases, see "Authoring files".

- **Tiles** are 8 x 8 pixels, row by row: 4 bits per pixel with the left pixel
  in the low half of the byte, or 8 bits.
- **Palettes** are 16-bit colours: 5 bits each of red, green and blue from the
  lowest bit up. Colour 0 of a row (4 bits) or of the table (8 bits) is
  transparent.
- **Screens** are 16-bit entries: bits 0 to 9 tile, 10 horizontal flip, 11
  vertical flip, 12 to 15 palette row (no meaning with 8 bits). 256 entries
  are 16 x 16 tiles. Longer screens are blocks of 32 x 32: 2048 entries are
  two blocks and 4096 are four in a square. Only the upper 24 of 32 rows fit
  on the display.

### 4 or 8 bits

The size of a tile set does not tell. The writes to the background control
registers do: all backgrounds have 4 bits, except the minimaps, the title
screen and `staff_roll_cake_8bit`. The sprites `player_select_*_8bit` and
`ed_star` have 8 bits as well.

### What belongs together

A screen does not name its tiles or its palette. The rule is

1. minimaps: `<stage>_NN_isc` uses `<stage>_icg` and `<stage>_icl`;
2. otherwise the files that the function loading the screen loads with it, to
   the tile number and the palette row it loads them to.

Where that gives the name of the screen itself the rule is short; the rest is
written down in the tables `SCREENS`, `SHEETS` and `SETUPS` of the tool. Tile
numbers matter: many mini-game screens start at tile 512, and many of their
palettes at row 3 because the rows below belong to something else.

Endings such as `_U`, `_EU` or `_P` mark regions and `_E _F _G _I _S`
languages; `_FGIS` is one screen for four languages. A screen without such an
ending is drawn once for each language its tiles exist in. In the Korean and
the Chinese release the files called `S` or `SPA` hold the Korean or Chinese
graphics.

## Graphics inside the programs

Some graphics are no files.

- **ARM9**: the boot notice, the logo, the messages for failed wireless play
  and downloads, the loading text and the signal icon. They are packed streams
  one behind the other. The tool finds them by the signal icon, the only
  stream of 0x540 bytes.
- **Overlay 4**: a sheet of buttons, a sheet for each large message of the
  mini-games, and two palettes. The European and the Chinese release have
  files in `MG` for the messages.
- **ARM9, debug font**: 256 plain 8 x 8 letters with a palette behind them,
  the same bytes in every release.
- **Overlay 7**: whole files of the authoring tool.

## Sprites

There are no cell files in the file system. A sprite is a list in a program,
8 bytes for each hardware sprite:

| offset | type | meaning |
|---|---|---|
| 0x00 | 3 u16 | the hardware's sprite attributes 0, 1 and 2 |
| 0x06 | u16 | 0xffff in the last record, otherwise 0 |

Positions are relative to the place the sprite is drawn at. Tiles are numbered
for the two-dimensional layout: a tile further down is 32 numbers later.

A list says nothing about its sheet either. The tool reads the code around it:

- In overlay 6 the code of each mini-game ends with the function that loads
  its graphics. The sheet of a list is the one loaded by the game that points
  to the list, directly, through a table or through a copy that a constructor
  makes at start.
- In the other programs there are only a few sets of sheets (`SETUPS`). Where
  several are possible, the tool takes the one in which the drawing does not
  run over the outline of the sprite.

The manifest has `assigned by` for every sprite. `code` and `tile numbers` are
certain, `outline` is a guess that is wrong for some of the small HUD parts.

## Authoring files

Overlay 7 contains files as the authoring tool saved them, and the European,
Korean and Chinese releases have eight more in `data/DSMT/EUR`.

| offset | type | meaning |
|---|---|---|
| 0x00 | char[4] | `NCCG` tiles, `NCCL` palette, `NCSC` screen, `NCOB` cells |
| 0x04 | u16 | 0xfeff |
| 0x06 | u16 | version |
| 0x08 | u32 | size of the file |
| 0x0c | u16 | size of the header, 16 |
| 0x0e | u16 | number of sections |

A section is a name of four letters, a u32 size that includes these eight
bytes, and its contents.

| file | section | contents |
|---|---|---|
| NCCG | `CHAR` | u32 width and height in tiles, u32 1 for 8 bits, tiles |
| NCCG | `ATTR` | u32 width and height, palette row of each tile (u8) |
| NCCL | `PALT` | u32 colours in a row, u32 rows, colours |
| NCSC | `SCRN` | u32 width and height, 2 unknown u32, screen entries |
| NCOB | `CELL` | u32 number of cells; for each a u32 number of parts and the parts |
| NCSC, NCOB, NCCG | `LINK` | name of the tile set or palette |

A part is 20 bytes: s16 x, s16 y, 8 bytes that are 0, u8 shape, u8 size (as in
the hardware), u8 0, u8 palette row, u32 tile.

Unknown: the sections `ESCR`, `CLRF`, `CLRC`, `CNUM`, `GRP `, `ANIM`, `ACTL`,
`MODE`, `ECMT` and `EXTR`. `CMNT` and `LABL` are comments and names of cells.

## Fonts

A character code is the position of the glyph in the font.

| font | glyphs |
|---|---|
| `d_2d_mario_3Dfont_*_ncg` | 8 x 16, 4 bits, 32 to a row |
| `d_2d_mario_3Dfont_16_16_*_ncg` | 16 x 16, 4 bits |
| Korean, ARM9 0x20891e8 | 866 glyphs, 16 x 16, 1 bit |
| Chinese, ARM9 0x208f360 | 1411 glyphs, 16 x 16, 1 bit |

The last two addresses are those of `kr` and `cn`. A glyph there is 32 bytes:
the left half, 16 rows of one byte with the leftmost pixel in the top bit, and
then the right half.

## Banner

At the offset 0x68 of the cartridge header: u16 version; from 0x20 the icon,
4 x 4 tiles with 4 bits; at 0x220 its palette; from 0x240 titles of 256 bytes
each in UTF-16: Japanese, English, French, German, Italian, Spanish, and from
version 2 on Chinese and from version 3 on Korean.

## Left over

- `d_2d_nintendo_logo_nsc`, and the four `mg_bg_smart_ball_lay*_00_nsc`: no
  code was found that loads them, and no tile set in the image makes a picture
  of them. The tool writes their entries as text.
- `mg_bg_jokyu_curling1_mato_nsc`: never loaded; it draws nothing.
- `koopa1_boss_icg`: minimap tiles without a palette or a screen. The tool
  draws them in grey.

## Not done

`data/DSMT/mdst_kira1_spa.bin` holds particle effects with small textures and
is not read by this tool.
