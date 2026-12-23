"""Build the module lists the analysis works on from a cartridge image."""

import struct

import analyze

SECURE_END = 0x800          # of the ARM9 program: filler with a few stubs


RUN_LIST = struct.pack("<3I", 0xE12FFF30,   # blx r0
                       0xE2844004,          # add r4, r4, #4
                       0xE3540000)          # cmp r4, #0


def static_constructors(image, ram):
    """Functions the start-up code calls one after the other. Their list ends
    with 0; the loop that walks it has its address in r4."""
    at = image.find(RUN_LIST)
    if at < 8 or at % 4:
        return []
    load, = struct.unpack_from("<I", image, at - 8)
    if load & 0xFFFFF000 != 0xE59F4000:     # ldr r4, [pc, #n]
        return []
    pos = struct.unpack_from("<I", image, at + (load & 0xFFF))[0] - ram
    out = []
    while 0 <= pos <= len(image) - 4:
        value, = struct.unpack_from("<I", image, pos)
        if not value:
            return out
        if value & 3 or not ram <= value < ram + len(image):
            break
        out.append(value)
        pos += 4
    return []


def arm9_modules(rom):
    image, (_, params) = rom.arm9_expanded(), rom.arm9_params()
    list_start, list_end, source, _, bss_end = params[:5]
    ram = rom.arm9_ram
    first = static_constructors(image, ram)
    main = analyze.Module("main", ram, image[:source - ram], bss=bss_end - source,
                          seeds=[(a, False) for a in [rom.arm9_entry] + first])
    main.constructors = first
    main.fill_from = ram + SECURE_END
    modules, at = [main], source - ram
    for i, entry in enumerate(range(list_start - ram, list_end - ram, 12)):
        dest, size, bss = struct.unpack_from("<3I", image, entry)
        modules.append(analyze.Module(("itcm", "dtcm")[i], dest,
                                      image[at:at + size], bss=bss))
        at += size
    for overlay in rom.overlays:
        data = overlay.expanded()
        words = struct.unpack_from(
            "<%dI" % ((overlay.init_end - overlay.init_start) // 4),
            data, overlay.init_start - overlay.ram)
        modules.append(analyze.Module(
            "ov%03d" % overlay.index, overlay.ram, data, bss=overlay.bss,
            seeds=[(w, False) for w in words if w],
            text_limit=overlay.init_start))
        modules[-1].constructors = [w for w in words if w]
    return modules


def analyze_arm9(rom):
    release = analyze.Release(arm9_modules(rom))
    release.run()
    return release


def arm7_modules(rom):
    """The ARM7 program proper is tiny; it copies the rest to private memory
    and to the top of main memory."""
    image, ram = rom.arm7_raw(), rom.arm7_ram
    end = ram + len(image)
    words = struct.unpack("<%dI" % (len(image) // 4), image[:len(image) & ~3])
    for i in range(1, min(0x400, len(words) - 1)):
        if words[i] == end and ram <= words[i - 1] < end:
            list_start, list_end, source, _, bss_end = words[i - 1:i + 4]
            break
    else:
        raise ValueError("ARM7 start-up parameters not found")
    modules = [analyze.Module("main7", ram, image[:source - ram], v5=False,
                              bss=bss_end - source, seeds=[(rom.arm7_entry, False)],
                              thumb_pointers=True)]
    at = source - ram
    for i, entry in enumerate(range(list_start - ram, list_end - ram, 12)):
        dest, size, bss = struct.unpack_from("<3I", image, entry)
        modules.append(analyze.Module(("wram7", "ram7")[i], dest,
                                      image[at:at + size], v5=False, bss=bss,
                                      thumb_pointers=True))
        at += size
    return modules


def analyze_arm7(rom):
    release = analyze.Release(arm7_modules(rom))
    release.run()
    return release
