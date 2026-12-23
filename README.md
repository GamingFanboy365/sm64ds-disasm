# sm64ds-disasm

A disassembly of Super Mario 64 DS that you make yourself: the repository
holds tools, names, comments and documentation, and generates the assembler
source from **your own ROM**. No part of the game is in here.

The generated source is complete. For every supported release it assembles to
the original programs, which are compressed again and packed into a cartridge
image identical to the ROM you started from.

## Progress

<!-- progress:begin -->
| Version | Rebuilds identically | Files with an extractor | Functions named | Count | Main program | Overlays | ARM7 |
|---|---|---:|---|---:|---:|---:|---:|
| USA | yes | 99.8 % | `#########...........` 49.5 % | 6065 of 12241 | 75.4 % | 34.5 % | 98.9 % |
| Japan | yes | 99.8 % | `#########...........` 49.4 % | 6060 of 12247 | 75.0 % | 34.5 % | 98.8 % |
| USA / Australia, revision 1 | yes | 99.8 % | `#########...........` 49.3 % | 6044 of 12249 | 75.0 % | 34.4 % | 98.8 % |
| Japan, revision 1 | yes | 99.8 % | `#########...........` 49.3 % | 6042 of 12254 | 74.8 % | 34.4 % | 98.8 % |
| USA kiosk demo | yes | 99.8 % | `#########...........` 49.2 % | 6037 of 12264 | 74.4 % | 34.4 % | 98.8 % |
| Europe | yes | 99.9 % | `#########...........` 49.2 % | 6044 of 12278 | 74.4 % | 34.4 % | 98.8 % |
| China | yes | 99.9 % | `#########...........` 48.9 % | 5998 of 12260 | 73.6 % | 34.3 % | 98.8 % |
| Korea | yes | 99.8 % | `###########.........` 57.3 % | 5736 of 10004 | 73.1 % | 43.3 % | 98.8 % |
<!-- progress:end -->

Measured by `tools/progress.py`, never by hand. Names are written for the USA
release and carried over to the same functions of the others. A function counts
as named when reading its code showed what it does, or when it is a member of a
class (known from the program's own type information) in a slot whose purpose is
known.

## Use

You need Python 3.10 or newer and GNU binutils for ARM
(`binutils-arm-none-eabi` on Debian and Ubuntu).

```
mkdir -p roms && cp /path/to/your.nds roms/us.nds
python3 tools/build.py roms/us.nds      # or --all for everything in roms/
```

The result is in `build/<release>/`: `arm9/*.s` and `arm7/*.s`, linked
`arm9.elf` and `arm7.elf` with all symbols, and `rebuilt.nds`.

## Assets

```
python3 tools/models.py roms/us.nds     # 3D models, textures, animations, previews
python3 tools/collision.py roms/us.nds  # collision maps as OBJ, JSON and pictures
python3 tools/levels.py roms/us.nds     # objects, exits, paths, cameras of every level
python3 tools/graphics2d.py roms/us.nds # tiles, screens, sprites, fonts, palettes, minimaps
python3 tools/text.py roms/us.nds       # all messages
python3 tools/sound.py roms/us.nds      # music as MIDI, samples as WAV, banks, effects
```

The files go to `build/assets/<release>/`. See `docs/` for the formats.

## Findings

- [The releases compared](docs/releases.md)
- [Left over in the ROM](docs/unused.md): stage select, crash screen, test
  levels, objects nobody creates

## License

CC0 1.0, see `LICENSE`. It covers what is in this repository. The game belongs
to its owners, and nothing generated from a ROM should be published.
