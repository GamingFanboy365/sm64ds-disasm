"""Build the module lists the analysis works on from a cartridge image."""

import struct

import analyze

SECURE_END = 0x800          # of the ARM9 program: filler with a few stubs


def arm9_modules(rom):
    image, (_, params) = rom.arm9_expanded(), rom.arm9_params()
    list_start, list_end, source, _, bss_end = params[:5]
    ram = rom.arm9_ram
    main = analyze.Module("main", ram, image[:source - ram],
                          bss=bss_end - source, seeds=[(rom.arm9_entry, False)])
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
