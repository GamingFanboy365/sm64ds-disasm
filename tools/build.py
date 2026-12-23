#!/usr/bin/env python3
"""Disassemble a cartridge image and prove that the result is complete.

    python3 tools/build.py roms/us.nds          one release
    python3 tools/build.py --all                every ROM found in roms/

For each release this writes build/<release>/arm9 and arm7 (assembler
source), assembles and links it with GNU binutils, compares every module with
the original, compresses the programs again and lays out a new cartridge
image, which has to be identical to the ROM that was put in.
"""

import argparse
import glob
import multiprocessing
import multiprocessing.pool
import os
import shutil
import struct
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import annotations  # noqa: E402
import blz          # noqa: E402
import disasm       # noqa: E402
import ndsrom       # noqa: E402
import program      # noqa: E402
import registers    # noqa: E402
import releases     # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PREFIX = os.environ.get("CROSS", "arm-none-eabi-")


def run(*command):
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError("%s failed:\n%s" % (command[0], result.stderr[:4000]))


def assemble(job):
    source, cpu = job
    target = source[:-2] + ".o"
    run(PREFIX + "as", "-mcpu=" + cpu, "-o", target, source)
    return target


def link(modules, files, absolute, folder, name):
    """Link all modules at their (overlapping) addresses into one ELF file."""
    script = os.path.join(folder, name + ".ld")
    with open(script, "w", encoding="utf-8") as f:
        f.write("SECTIONS\n{\n")
        for m in modules:
            f.write("  .%s 0x%08x : {\n" % (m.name, m.base))
            for path in files[m.name]:
                f.write('    "%s"(.%s)\n' % (path[:-2] + ".o", m.name))
            f.write("  }\n")
        f.write("  /DISCARD/ : { *(.ARM.attributes) *(.text) *(.data) *(.bss) }\n}\n")
        for symbol, value in sorted(absolute.items(), key=lambda kv: kv[1]):
            f.write("%s = 0x%08x;\n" % (symbol, value))
    elf = os.path.join(folder, name + ".elf")
    objects = [p[:-2] + ".o" for m in modules for p in files[m.name]]
    run(PREFIX + "ld", "--use-blx", "--no-check-sections",
        "--no-warn-rwx-segments", "-T", script,
        "-o", elf, *objects)
    return elf


def sections(elf):
    """{section name: contents} of a 32-bit little-endian ELF file."""
    with open(elf, "rb") as f:
        data = f.read()
    offset, = struct.unpack_from("<I", data, 0x20)
    size, count, strings = struct.unpack_from("<3H", data, 0x2E)
    heads = [struct.unpack_from("<10I", data, offset + i * size) for i in range(count)]
    names = heads[strings][4]
    out = {}
    for head in heads:
        start = names + head[0]
        name = data[start:data.index(b"\0", start)].decode()
        if head[1] == 1:
            out[name] = data[head[4]:head[4] + head[5]]
    return out


def source_files(release, folder, regs, notes, names):
    shutil.rmtree(folder, ignore_errors=True)
    writer = disasm.Writer(release, names, notes, regs)
    return writer, writer.write(folder)


def pack_overlay(data):
    return blz.compress(data)


def pack_arm9(job):
    data, keep = job
    return data if keep is None else blz.compress(data, keep)


def build(path, pool, out=None):
    started = time.time()
    with open(path, "rb") as f:
        image = f.read()
    release_name = releases.identify(image)
    label = release_name or os.path.splitext(os.path.basename(path))[0]
    if release_name is None:
        print("%s: not a known release, trying anyway" % path)
    rom = ndsrom.Rom(image)
    folder = os.path.join(out or os.path.join(ROOT, "build"), label)
    os.makedirs(folder, exist_ok=True)
    rebuilt, problems = {}, []
    jobs, parts = [], []
    for side, analyse, cpu, regs in (
            ("arm9", program.analyze_arm9, "arm946e-s", registers.ARM9),
            ("arm7", program.analyze_arm7, "arm7tdmi", registers.ARM7)):
        release = analyse(rom)
        names, notes = annotations.all_names(release_name, side, release)
        writer, files = source_files(release, os.path.join(folder, side), regs,
                                     notes, disasm.Names(names))
        jobs += [(p, cpu) for m in release.modules for p in files[m.name]]
        parts.append((side, release, writer, files))
    pool.map(assemble, sorted(jobs, key=lambda j: -os.path.getsize(j[0])), 1)
    for side, release, writer, files in parts:
        elf = link(release.modules, files, writer.absolute, folder, side)
        built = sections(elf)
        for m in release.modules:
            got = built.get("." + m.name, b"")
            rebuilt[m.name] = got
            if got != m.data:
                at = next((i for i, (a, b) in enumerate(zip(got, m.data)) if a != b),
                          min(len(got), len(m.data)))
                problems.append("%s differs at 0x%08x" % (m.name, m.base + at))
    if not problems:
        problems += repack(rom, rebuilt, pool, folder, image)
    functions = sum(len(m.starts) for _, r, _, _ in parts for m in r.modules)
    print("%-5s %s  %d functions, %d source files, %.1f s" % (
        label, "FAILED" if problems else "identical", functions, len(jobs),
        time.time() - started))
    for problem in problems[:20]:
        print("      " + problem)
    sys.stdout.flush()
    return not problems


def build_alone(job):
    """One release per process; the assembler runs from threads."""
    with multiprocessing.pool.ThreadPool(2) as pool:
        return build(job[0], pool, job[1])


def repack(rom, rebuilt, pool, folder, image):
    """Put the rebuilt modules back into a cartridge image."""
    offset, params = rom.arm9_params()
    ram = rom.arm9_ram
    original = rom.arm9_expanded()
    table = original[params[0] - ram:params[1] - ram]
    arm9 = rebuilt["main"] + rebuilt["itcm"] + rebuilt["dtcm"] + table
    arm9 += original[len(arm9):]
    arm7_image = rom.arm7_raw()
    arm7 = rebuilt["main7"] + rebuilt["wram7"] + rebuilt["ram7"]
    arm7 += arm7_image[len(arm7):]          # the block list
    packed = pool.map_async(pack_overlay, [rebuilt["ov%03d" % o.index]
                                           for o in rom.overlays], 1)
    main = pool.map(pack_arm9, [(arm9, rom.arm9_keep())])[0]
    result = ndsrom.rebuild(rom, main, arm7, packed.get())
    path = os.path.join(folder, "rebuilt.nds")
    with open(path, "wb") as f:
        f.write(result)
    if result == image:
        return []
    at = next((i for i, (a, b) in enumerate(zip(result, image)) if a != b), -1)
    return ["cartridge image differs at offset %#x" % at]


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("roms", nargs="*", help="cartridge images")
    parser.add_argument("--all", action="store_true", help="every ROM in roms/")
    parser.add_argument("--out", help="output folder (default: build/)")
    args = parser.parse_args()
    paths = list(args.roms)
    if args.all:
        paths += sorted(glob.glob(os.path.join(ROOT, "roms", "*.nds")))
    if not paths:
        parser.error("no ROM given")
    if not shutil.which(PREFIX + "as"):
        sys.exit("GNU binutils for ARM not found (%sas)" % PREFIX)
    if len(paths) == 1:
        with multiprocessing.Pool() as pool:
            results = [build(paths[0], pool, args.out)]
    else:
        with multiprocessing.Pool(min(len(paths), os.cpu_count() or 1)) as pool:
            results = pool.map(build_alone, [(p, args.out) for p in paths], 1)
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
