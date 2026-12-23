# sm64ds-disasm

A disassembly of Super Mario 64 DS that you make yourself: the repository
holds tools, names, comments and documentation, and generates the assembler
source from **your own ROM**. No part of the game is in here.

The generated source is complete. For every supported release it assembles to
the original programs, which are compressed again and packed into a cartridge
image identical to the ROM you started from.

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
```

The files go to `build/assets/<release>/`. See `docs/` for the formats.

## License

CC0 1.0, see `LICENSE`. It covers what is in this repository. The game belongs
to its owners, and nothing generated from a ROM should be published.
