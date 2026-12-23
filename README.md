# sm64ds-disasm

A disassembly of Super Mario 64 DS that you make yourself: the repository
holds tools, names, comments and documentation, and generates the assembler
source from **your own ROM**. No part of the game is in here.

The generated source is complete. For every supported release it assembles to
the original programs, which are compressed again and packed into a cartridge
image identical to the ROM you started from.

## Progress

<!-- progress:begin -->
| | | | Count |
|---|---|---:|---:|
| **ROMs rebuilt identically** | `####################` | 100.0 % | 8 of 8 |
| **Files with an extractor** | `###################.` | 99.8 % | 1831 of 1833 |
| **Functions named** | `#######.............` | 36.5 % | 4490 of 12285 |
| - main program | `##############......` | 74.0 % | 2309 of 3119 |
| - overlays | `#####...............` | 26.2 % | 2181 of 8298 |
| - ARM7 | `....................` | 0.0 % | 0 of 868 |
| Named or placed in a class | `#######.............` | 38.9 % | 4786 of 12285 |
| Bytes of code in named functions | `######..............` | 31.0 % | 749024 of 2413608 |
<!-- progress:end -->

Measured in the USA release by `tools/progress.py`, never by hand. A function
counts as named when reading its code showed what it does, or when it is a
member of a class (known from the program's own type information) in a slot
whose purpose is known.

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
