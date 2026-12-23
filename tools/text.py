#!/usr/bin/env python3
"""Extract the game's messages as text.

    python3 tools/text.py ROM [--out build/assets/<release>/text]

Every data/message/msg_data_<language>.bin becomes <language>.json (index,
box size, text and raw control codes of each message) and <language>.txt (the
same text, easier to read). summary.json compares the languages: which
messages are blank in one language only, and so on. The format is described in
docs/formats-text.md.

In the text, {...} is a control code or a symbol that has no letter; a code
this tool does not know is written as {0x..}, never left out.
"""

import argparse
import collections
import json
import os
import struct
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import lz77         # noqa: E402
import ndsrom       # noqa: E402
import releases     # noqa: E402

FOLDER = "data/message/"
PREFIX = "msg_data_"

NARROW, WIDE = 1, 2     # bytes per character
SPACE, NEW_LINE, CONTROL, END = 0xFC, 0xFD, 0xFE, 0xFF

LANGUAGES = {"eng": "English", "nes": "English", "frn": "French",
             "gmn": "German", "itl": "Italian", "spn": "Spanish",
             "jpn": "Japanese", "hn": "Korean", "zh": "Chinese"}


class FormatError(ValueError):
    pass


# --- character codes -------------------------------------------------------
#
# A character code is the position of the glyph in the font, so these strings
# are readings of the font sheets that graphics2d.py draws.

NONE = "\0"         # no glyph at this position
PAD = ["{+}", None, "{A}", None, "{B}", None, "{X}", None, "{Y}", None,
       "{L}", None, "{R}"]

LATIN = ("0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ[]?!~,\u201c\u201d\u00b7"
         "abcdefghijklmnopqrstuvwxyz-.\u2019:;& /" + NONE)

# The Korean and the Chinese font share their first 100 characters.
EAST_ASIAN = (LATIN[:77] + "。、…ー \0×★☆" + NONE * 14)

# The other characters of the Asian fonts are not in this repository: the lists
# would be long copies of what is in the ROM. If this file exists, it has them:
# {"jpn": all characters of the Japanese font, "hn" and "zh": the characters
# after the first 100 of the Korean and the Chinese one}, in the order of the
# font. Without it their codes are written as {0x..}.
CHARACTERS = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "build", "characters.json")


def font_order(language):
    if not os.path.exists(CHARACTERS):
        return ""
    with open(CHARACTERS, encoding="utf-8") as f:
        return json.load(f).get(language, "")


def western():
    """256 characters: LATIN, then the upper half of code page 1252."""
    table = list(LATIN)
    for code in range(0x80, 0x100):
        try:
            table.append(bytes([code]).decode("cp1252"))
        except UnicodeDecodeError:
            table.append(NONE)
    table += "()*[]"
    return table


def with_symbols(table):
    """Add the symbols at the end of the 8-pixel font: 0xEE and up."""
    table = list(table) + [NONE] * (256 - len(table))
    table[0xEE:0xF2] = ["{coin}", "×", "★", "☆"]
    table[0xF2:0xFF] = [item or NONE for item in PAD]
    return table


def charset(language, encoding):
    """(bytes per character, characters by code) of a message file."""
    if encoding == 2:
        table = list(EAST_ASIAN + font_order("hn"))
    elif encoding == 4:
        table = list(EAST_ASIAN + font_order("zh"))
    elif language == "jpn":
        table = list(font_order("jpn"))
        table += [NONE] * (256 - len(table))
        table[0xCE] = "{coin}"
        table[0xF2:0xFF] = [item or NONE for item in PAD]
        return NARROW, table
    elif encoding in (1, 3):
        return NARROW, with_symbols(western())
    else:
        raise FormatError("unknown encoding %d" % encoding)
    table[82] = "{coin}"
    table[86:99] = [item or NONE for item in PAD]
    return WIDE, table


# --- the file --------------------------------------------------------------

Message = collections.namedtuple("Message", "offset width rows")


def parse(data):
    """(encoding, message entries, text bytes) of an unpacked file."""
    if data[:8] != b"GSEM1gmb":
        raise FormatError("not a message file")
    count, encoding = struct.unpack_from("<II", data, 12)
    sections, at = {}, 32
    for _ in range(count):
        name, size = struct.unpack_from("<4sI", data, at)
        if size < 8 or at + size > len(data) + 1:   # the last one lacks a byte
            raise FormatError("section of %d bytes at 0x%x" % (size, at))
        sections[name] = data[at + 8:at + size]
        at += size
    info, text = sections[b"1FNI"], sections[b"1TAD"]
    number, size = struct.unpack_from("<HH", info)
    # The entry size says 64, but the entries are 8 bytes and the program
    # steps by 8 as well.
    if size != 64:
        raise FormatError("entry size %d" % size)
    return encoding, [Message(*struct.unpack_from("<IHB", info, 8 + 8 * i))
                      for i in range(number)], text


def control(raw):
    """Readable form of one control code."""
    kind = raw[2] if len(raw) > 2 else None
    if len(raw) >= 5:
        value = raw[3] << 8 | raw[4]
        if kind == 1 and value == 0 and len(raw) >= 7:
            return {0: "{stars missing to %d}", 1: "{key count:%d}",
                    2: "{rabbits missing to %d}"}.get(
                        raw[5], "{number %d:%%d}" % raw[5]) % raw[6]
        if kind == 1 and value == 1:
            return "{user name}"
        if kind == 2:
            return "{choice:%d}" % value
        if kind == 3 and value < 7:
            return PAD[value * 2]
    return "{%s}" % raw.hex()


def decode(text, offset, wide, table):
    """(text, raw control codes, offset after the end) of one message."""
    out, controls, at = [], [], offset
    while True:
        if at >= len(text):
            raise FormatError("message at 0x%x has no end" % offset)
        code = text[at]
        if code == END:
            return "".join(out), controls, at + 1
        if code == NEW_LINE:
            out.append("\n")
            at += 1
        elif code == CONTROL:
            size = text[at + 1] if at + 1 < len(text) else 0
            if size < 3 or at + size > len(text):
                raise FormatError("control code of %d bytes at 0x%x"
                                  % (size, at))
            raw = text[at:at + size]
            controls.append(raw.hex())
            out.append(control(raw))
            at += size
        elif wide == WIDE and code == SPACE:
            out.append(" ")
            at += 1
        else:
            if wide == WIDE:
                if at + 1 >= len(text):
                    raise FormatError("message at 0x%x has no end" % offset)
                code = code << 8 | text[at + 1]
            known = code < len(table) and table[code] != NONE
            out.append(table[code] if known else "{0x%0*x}" % (wide * 2, code))
            at += wide


def convert(name, data):
    """Everything known about one message file, as plain data."""
    encoding, entries, text = parse(data)
    language = name[len(PREFIX):].split(".")[0]
    wide, table = charset(language, encoding)
    messages, used = [], bytearray(len(text))
    for index, entry in enumerate(entries):
        words, controls, end = decode(text, entry.offset, wide, table)
        used[entry.offset:end] = b"\1" * (end - entry.offset)
        messages.append({"index": index, "offset": entry.offset,
                         "width": entry.width, "rows": entry.rows,
                         "text": words, "controls": controls})
    left = [at for at in range(len(text)) if not used[at]
            and text[at] not in (0, END)]
    return {"file": name, "language": LANGUAGES.get(language, language),
            "encoding": encoding, "bytes per character": wide,
            "count": len(messages), "unreferenced bytes": len(left),
            "messages": messages}


def compare(files):
    """What differs between the languages of one release."""
    out = {"files": {}, "blank in some languages only": {}}
    blank = {}
    for name, table in files.items():
        texts = [message["text"].strip() for message in table["messages"]]
        blank[name] = {i for i, text in enumerate(texts) if not text}
        out["files"][name] = {
            "language": table["language"], "messages": table["count"],
            "blank": len(blank[name]), "encoding": table["encoding"],
            "unknown codes": sum(text.count("{0x") for text in texts),
            "unreferenced bytes": table["unreferenced bytes"]}
    if blank:
        everywhere = set.intersection(*blank.values())
        out["blank everywhere"] = sorted(everywhere)
        for name, table in files.items():
            some = sorted(blank[name] - everywhere)
            out["blank in some languages only"][name] = some
    return out


def as_text(table):
    lines = ["%s, %s, %d messages" % (table["file"], table["language"],
                                     table["count"])]
    for message in table["messages"]:
        lines += ["", "[%d] box %d pixels, %d rows" % (
            message["index"], message["width"], message["rows"]),
            message["text"]]
    return "\n".join(lines) + "\n"


def write(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as out:
        out.write(text)


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("rom")
    parser.add_argument("--out", help="default build/assets/<release>/text")
    args = parser.parse_args()
    with open(args.rom, "rb") as source:
        data = source.read()
    release = releases.identify(data) or "unknown"
    out = args.out or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "build", "assets", release, "text")
    os.makedirs(out, exist_ok=True)

    rom = ndsrom.Rom(data)
    done, failed = {}, []
    for file_id, path in sorted(rom.names().items()):
        if not path.startswith(FOLDER):
            continue
        name = path[len(FOLDER):]
        try:
            table = convert(name, lz77.load(rom.file(file_id)))
        except Exception as error:      # reported below, never hidden
            traceback.print_exc()
            failed.append("%s: %s" % (path, error))
            continue
        stem = name[len(PREFIX):].split(".")[0]
        write(os.path.join(out, stem + ".json"),
              json.dumps(table, ensure_ascii=False, indent=1) + "\n")
        write(os.path.join(out, stem + ".txt"), as_text(table))
        done[stem] = table
        print("%-26s %-9s %d messages" % (name, table["language"],
                                         table["count"]))
    summary = compare(done)
    write(os.path.join(out, "summary.json"),
          json.dumps(summary, ensure_ascii=False, indent=1) + "\n")
    unknown = sum(item["unknown codes"] for item in summary["files"].values())
    print("text: %d files done, %d failed, %d unknown character codes -> %s"
          % (len(done), len(failed), unknown, out))
    for line in failed:
        print("FAILED " + line)
    if not done:
        print("FAILED no message files found")
    return 1 if failed or not done else 0


if __name__ == "__main__":
    sys.exit(main())
