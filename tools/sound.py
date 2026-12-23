#!/usr/bin/env python3
"""Extract the sound archive: sequences to MIDI, samples to WAV, banks to JSON.

    python3 tools/sound.py ROM [--out DIR] [--only SUBSTRING]

The formats are described in docs/formats-sound.md.
"""

import argparse
import array
import collections
import json
import multiprocessing
import os
import struct
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import ndsrom       # noqa: E402
import releases     # noqa: E402

KINDS = ("sequence", "sequence archive", "bank", "wave archive", "player",
         "group", "stream player", "stream")


class FormatError(ValueError):
    pass


# -- the archive ------------------------------------------------------------

class Archive:
    """The sound archive: names, records and files."""

    def __init__(self, data):
        if data[:4] != b"SDAT":
            raise FormatError("not a sound archive")
        self.data = data
        header, count = struct.unpack_from("<HH", data, 12)
        blocks = {}
        for i in range(count):
            at, _ = struct.unpack_from("<2I", data, 16 + 8 * i)
            if at:
                blocks[data[at:at + 4]] = at
        self.info, fat = blocks[b"INFO"], blocks[b"FAT "]
        self.symbols = blocks.get(b"SYMB")
        self.spans = [struct.unpack_from("<2I", data, fat + 12 + 16 * i)
                      for i in range(self.word(fat + 8))]
        self.records = [self.offsets(self.info, k) for k in range(8)]
        self.names = [[None] * len(r) for r in self.records]
        self.inner = {}         # names inside sequence archives
        if self.symbols:
            for kind in range(8):
                if kind == 1:
                    self.names[1] = self.nested_names()
                    continue
                for i, at in enumerate(self.offsets(self.symbols, kind)):
                    if i < len(self.names[kind]):
                        self.names[kind][i] = self.text(at)

    def word(self, at):
        return struct.unpack_from("<I", self.data, at)[0]

    def offsets(self, block, kind):
        table = self.word(block + 8 + 4 * kind)
        if not table:
            return []
        count = self.word(block + table)
        return struct.unpack_from("<%dI" % count, self.data, block + table + 4)

    def text(self, at):
        if not at:
            return None
        at += self.symbols
        return self.data[at:self.data.index(b"\0", at)].decode("ascii")

    def nested_names(self):
        table = self.symbols + self.word(self.symbols + 12)
        out = []
        for i in range(self.word(table)):
            name, inner = struct.unpack_from("<2I", self.data,
                                             table + 4 + 8 * i)
            out.append(self.text(name))
            if inner:
                inner += self.symbols
                self.inner[i] = [self.text(self.word(inner + 4 + 4 * k))
                                 for k in range(self.word(inner))]
        return out

    def file(self, index):
        at, size = self.spans[index]
        return self.data[at:at + size]

    def record(self, kind, index, layout):
        at = self.records[kind][index]
        return struct.unpack_from(layout, self.data, self.info + at) \
            if at else None

    def name(self, kind, index):
        names = self.names[kind]
        name = names[index] if index < len(names) else None
        return name or "%s_%03d" % (KINDS[kind].replace(" ", "_"), index)


def body(data, magic):
    """Check the header of a file of the archive; offset of its data block."""
    if data[:4] != magic or data[16:20] != b"DATA":
        raise FormatError("%r instead of %r" % (bytes(data[:4]), magic))
    size, = struct.unpack_from("<I", data, 8)
    if size > len(data):
        raise FormatError("file is cut off")
    return 16


# -- samples ----------------------------------------------------------------

STEPS = (
        7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31, 34, 37,
        41, 45, 50, 55, 60, 66, 73, 80, 88, 97, 107, 118, 130, 143, 157, 173,
        190, 209, 230, 253, 279, 307, 337, 371, 408, 449, 494, 544, 598, 658,
        724, 796, 876, 963, 1060, 1166, 1282, 1411, 1552, 1707, 1878, 2066,
        2272, 2499, 2749, 3024, 3327, 3660, 4026, 4428, 4871, 5358, 5894,
        6484, 7132, 7845, 8630, 9493, 10442, 11487, 12635, 13899, 15289,
        16818, 18500, 20350, 22385, 24623, 27086, 29794, 32767)


def _adpcm_table():
    """(change, next step number) for step number * 16 + nibble."""
    out = []
    for index, step in enumerate(STEPS):
        for nibble in range(16):
            change = step >> 3
            for bit, part in ((1, step >> 2), (2, step >> 1), (4, step)):
                if nibble & bit:
                    change += part
            move = (-1, -1, -1, -1, 2, 4, 6, 8)[nibble & 7]
            out.append((-change if nibble & 8 else change,
                        min(max(index + move, 0), 88) * 16))
    return out


ADPCM = _adpcm_table()


def adpcm(data):
    """IMA-ADPCM with the start value and step number in the first word."""
    value, index = struct.unpack_from("<hH", data)
    index = min(index & 0x7F, 88) * 16
    out = array.array("h")
    add, table = out.append, ADPCM
    for byte in data[4:]:
        change, index = table[index + (byte & 15)]
        value += change
        if value > 32767:
            value = 32767
        elif value < -32767:
            value = -32767
        add(value)
        change, index = table[index + (byte >> 4)]
        value += change
        if value > 32767:
            value = 32767
        elif value < -32767:
            value = -32767
        add(value)
    return out


Wave = collections.namedtuple("Wave", "kind rate timer loop bits samples")
WAVE_KINDS = ("PCM8", "PCM16", "IMA-ADPCM")


def read_wave(data):
    """One sample: 12 bytes of header, then the data. The loop is
    (first, one past last) in samples, or None."""
    kind, looped, rate, timer, start, length = struct.unpack_from(
        "<BBHHHI", data)
    if kind > 2:
        raise FormatError("wave of unknown kind %d" % kind)
    size = (start + length) * 4
    raw = data[12:12 + size]
    if len(raw) != size:
        raise FormatError("wave is cut off")
    if kind == 0:
        samples, bits = bytes(b ^ 0x80 for b in raw), 8
        first, last = start * 4, size
    elif kind == 1:
        samples, bits = raw, 16
        first, last = start * 2, size // 2
    else:
        values = adpcm(raw)
        if sys.byteorder == "big":
            values.byteswap()
        samples, bits = values.tobytes(), 16
        first, last = max(start - 1, 0) * 8, len(values)
    return Wave(WAVE_KINDS[kind], rate, timer,
                (first, last) if looped else None, bits, samples)


def wav_file(wave):
    """The bytes of a WAV file, with the loop in an `smpl` chunk."""
    width = wave.bits // 8
    chunks = [(b"fmt ", struct.pack("<HHIIHH", 1, 1, wave.rate,
                                    wave.rate * width, width, wave.bits)),
              (b"data", wave.samples)]
    if wave.loop:
        first, last = wave.loop
        chunks.append((b"smpl", struct.pack(
            "<9I6I", 0, 0, 10 ** 9 // max(wave.rate, 1), 60, 0, 0, 0, 1, 0,
            0, 0, first, last - 1, 0, 0)))
    out = b"".join(name + struct.pack("<I", len(content)) + content
                   + b"\0" * (len(content) & 1) for name, content in chunks)
    return b"RIFF" + struct.pack("<I", len(out) + 4) + b"WAVE" + out


def read_wave_archive(data):
    """[contents of each sample]"""
    at = body(data, b"SWAR") + 8 + 32
    count, = struct.unpack_from("<I", data, at)
    starts = list(struct.unpack_from("<%dI" % count, data, at + 4))
    ends = starts[1:] + [len(data)]
    return [data[a:b] for a, b in zip(starts, ends)]


# -- banks -------------------------------------------------------------------

def _sound(kind, data, at):
    wave, archive, key, attack, decay, sustain, release, pan = \
        struct.unpack_from("<HH6B", data, at)
    out = {"kind": {1: "wave", 2: "pulse", 3: "noise"}.get(kind, kind)}
    if kind == 1:
        out.update({"archive": archive, "wave": wave})
    elif kind == 2:
        out["duty"] = wave
    out.update({"key": key, "attack": attack, "decay": decay,
                "sustain": sustain, "release": release, "pan": pan})
    return out


def read_bank(data):
    """[instrument]: None, one sound, or sounds by key range."""
    at = body(data, b"SBNK") + 8 + 32
    count, = struct.unpack_from("<I", data, at)
    out = []
    for i in range(count):
        entry, = struct.unpack_from("<I", data, at + 4 + 4 * i)
        kind, place = entry & 0xFF, entry >> 8
        if kind == 0:
            out.append(None)
        elif kind < 16:
            out.append(_sound(kind, data, place))
        elif kind == 16:            # a sound for every key
            low, high = data[place], data[place + 1]
            out.append({"keys": [low, high], "sounds": [
                {"low": low + k, "high": low + k, **_sound(
                    *struct.unpack_from("<H", data, place + 2 + 12 * k),
                    data, place + 4 + 12 * k)}
                for k in range(high - low + 1)]})
        elif kind == 17:            # up to eight ranges of keys
            sounds, low = [], 0
            for k, high in enumerate(data[place:place + 8]):
                if not high:
                    break
                part = place + 8 + 12 * k
                sounds.append({"low": low, "high": high, **_sound(
                    *struct.unpack_from("<H", data, part), data, part + 2)})
                low = high + 1
            out.append({"sounds": sounds})
        else:
            raise FormatError("instrument of unknown kind %d" % kind)
    return out


def bank_waves(bank):
    """{(archive slot, wave number)} a bank plays."""
    found = set()
    for instrument in bank:
        for sound in (instrument or {}).get("sounds", [instrument or {}]):
            if sound.get("kind") == "wave":
                found.add((sound["archive"], sound["wave"]))
    return found


# -- sequences ---------------------------------------------------------------

# Commands by the operands behind them: b byte, h 16-bit, v variable length.
OPERANDS = {0x80: "v", 0x81: "v", 0xD6: "b", 0xE0: "h", 0xE1: "h", 0xE3: "h",
            0xFE: "h", 0xFC: "", 0xFD: "", 0xFF: ""}
OPERANDS.update({c: "b" for c in range(0xC0, 0xD6)})
VARIABLES = {
    0xB0: lambda a, b: b, 0xB1: lambda a, b: a + b, 0xB2: lambda a, b: a - b,
    0xB3: lambda a, b: a * b, 0xB4: lambda a, b: int(a / b) if b else a,
    0xB5: lambda a, b: a << b if b >= 0 else a >> -b,
    0xB6: lambda a, b: abs(b) // 2 * (1 if b >= 0 else -1),
    0xB8: lambda a, b: a == b, 0xB9: lambda a, b: a >= b,
    0xBA: lambda a, b: a > b, 0xBB: lambda a, b: a <= b,
    0xBC: lambda a, b: a < b, 0xBD: lambda a, b: a != b}
CONTROLLERS = {0xC0: 10, 0xC1: 7, 0xCA: 1, 0xCE: 65, 0xCF: 5, 0xD5: 11}
NAMES = {0xC2: "master volume", 0xC6: "priority", 0xC8: "tie",
         0xC9: "portamento from key", 0xCB: "modulation speed",
         0xCC: "modulation type", 0xCD: "modulation range", 0xD0: "attack",
         0xD1: "decay", 0xD2: "sustain", 0xD3: "release",
         0xD6: "print variable", 0xE0: "modulation delay",
         0xE3: "sweep pitch"}
LIMIT = 20000                   # commands per track


class Track:
    """Plays one track and collects its MIDI events."""

    def __init__(self, player, number, at):
        self.player, self.number, self.at = player, number, at
        self.tick = 0
        self.events = []        # (tick, order, bytes)
        self.loop = None
        self.notes = 0

    def event(self, *content, order=1, tick=None):
        self.events.append((self.tick if tick is None else tick, order,
                            bytes(content)))

    def text(self, kind, message):
        raw = message.encode("ascii")
        self.event(0xFF, kind, len(raw), *raw)

    def byte(self):
        value = self.player.data[self.at]
        self.at += 1
        return value

    def number_at(self, kind):
        if kind == "b":
            return self.byte()
        if kind == "h":
            low = self.byte()
            value = low | self.byte() << 8
            return value - 0x10000 if value & 0x8000 else value
        value = 0
        while True:
            byte = self.byte()
            value = value << 7 | byte & 0x7F
            if not byte & 0x80:
                return value

    def last_operand(self, kind, prefix):
        """The last operand of a command can be random or a variable."""
        if prefix == 0xA0:
            low = self.number_at("h")
            high = self.number_at("h")
            self.player.notes["random values"] += 1
            return (low + high) // 2
        if prefix == 0xA1:
            self.player.notes["values from variables"] += 1
            return self.player.variables[self.byte()]
        return self.number_at(kind)

    def play(self):
        player, channel = self.player, self.number
        stack, seen = [], {}
        wait, shift, condition, open_notes = True, 0, True, []
        for _ in range(LIMIT):
            here = self.at
            seen.setdefault((here, len(stack)), self.tick)
            command = self.byte()
            allowed, prefix = True, None
            if command == 0xA2:
                allowed, command = condition, self.byte()
                player.notes["conditions"] += 1
            if command in (0xA0, 0xA1):
                prefix, command = command, self.byte()
            if command < 0x80:                      # a note
                velocity = self.byte()
                length = self.last_operand("v", prefix)
                if not allowed:
                    continue
                key = min(max(command + shift, 0), 127)
                self.event(0x90 | channel, key, velocity & 0x7F, order=2)
                self.notes += 1
                if length:
                    self.event(0x80 | channel, key, 0, order=0,
                               tick=self.tick + length)
                else:           # sounds for as long as its sample
                    open_notes.append((key, self.tick))
                    player.notes["notes without end"] += 1
                if wait:
                    self.tick += length
                continue
            if command == 0x93:
                number = self.byte()
                at = self.address()
                if allowed:
                    player.open(number, at, self.tick)
                continue
            if command in (0x94, 0x95):
                at = self.address()
                if not allowed:
                    continue
                if command == 0x95:
                    stack.append(("call", self.at))
                    self.at = at
                    continue
                if (at, len(stack)) in seen and player.data[here] != 0xA2:
                    self.end_loop(seen[at, len(stack)])
                    break
                self.at = at
                continue
            if 0xB0 <= command <= 0xBD:
                name = self.byte()
                value = self.last_operand("h", prefix)
                if command not in VARIABLES:
                    raise FormatError("unknown command %02x" % command)
                if allowed:
                    got = VARIABLES[command](player.variables[name], value)
                    if command < 0xB8:
                        player.variables[name] = got
                    else:
                        condition = got
                continue
            if command == 0xD4:
                count = self.last_operand("b", prefix)
                if allowed:
                    stack.append(("loop", self.at, count, self.tick))
                continue
            if command not in OPERANDS:
                raise FormatError("unknown command %02x at %x" % (command,
                                                                  here))
            kind = OPERANDS[command]
            value = self.last_operand(kind, prefix) if kind else 0
            if not allowed:
                continue
            if command == 0xFF:
                break
            if command == 0xFC:
                if not stack or stack[-1][0] != "loop":
                    raise FormatError("loop end without a start")
                _, at, count, tick = stack.pop()
                if count == 0:
                    self.end_loop(tick)
                    break
                if count > 1:
                    stack.append(("loop", at, count - 1, tick))
                    self.at = at
            elif command == 0xFD:
                if not stack or stack[-1][0] != "call":
                    raise FormatError("return without a call")
                self.at = stack.pop()[1]
            elif command == 0x80:
                self.tick += value
            elif command == 0x81:
                if value >> 7:
                    self.event(0xB0 | channel, 0, value >> 14 & 0x7F)
                    self.event(0xB0 | channel, 32, value >> 7 & 0x7F)
                self.event(0xC0 | channel, value & 0x7F)
                player.programs.add(value)
            elif command == 0xC3:
                shift = value - 256 if value > 127 else value
            elif command == 0xC4:
                bend = value - 256 if value > 127 else value
                bend = min(max(8192 + bend * 64, 0), 16383)
                self.event(0xE0 | channel, bend & 0x7F, bend >> 7)
            elif command == 0xC5:
                for control, content in ((101, 0), (100, 0),
                                         (6, value & 0x7F)):
                    self.event(0xB0 | channel, control, content)
            elif command == 0xC7:
                wait = bool(value)
            elif command == 0xE1:
                player.tempo(self.tick, max(value, 1))
            elif command == 0xFE:
                pass                                # which tracks are used
            elif command in CONTROLLERS:
                self.event(0xB0 | channel, CONTROLLERS[command],
                           min(max(value, 0), 127))
            else:
                self.text(1, "%s %d" % (NAMES[command], value))
        else:
            player.notes["tracks cut off"] += 1
        for key, tick in open_notes:
            self.event(0x80 | channel, key, 0, order=0,
                       tick=max(self.tick, tick + 1))

    def address(self):
        low = self.byte()
        return low | self.byte() << 8 | self.byte() << 16

    def end_loop(self, tick):
        self.loop = tick, self.tick
        self.event(0xFF, 6, 9, *b"loopStart", tick=tick, order=1)
        self.event(0xFF, 6, 7, *b"loopEnd", order=1)


class Sequence:
    """Plays the commands from `at` and turns them into a MIDI file. What
    depends on chance uses the middle value; variables start as -1."""

    def __init__(self, data, at=0):
        self.data = data
        self.variables = collections.defaultdict(lambda: -1)
        self.notes = collections.Counter()
        self.programs = set()
        self.tempos = []
        self.tracks = []
        self.opened = {(0, at)}
        self.queue = [(0, at, 0)]
        while self.queue:
            number, at, tick = self.queue.pop(0)
            track = Track(self, number, at)
            track.tick = tick
            self.tracks.append(track)
            track.play()
        self.tracks.sort(key=lambda t: t.number)

    def open(self, number, at, tick):
        if number > 15:
            raise FormatError("track %d opened" % number)
        if any(number == n for n, _ in self.opened):
            self.notes["tracks started again"] += 1
        if (number, at) not in self.opened:
            self.opened.add((number, at))
            self.queue.append((number, at, tick))

    def tempo(self, tick, value):
        self.tempos.append((tick, 1, b"\xFF\x51\x03" + (
            60000000 // value).to_bytes(3, "big")))

    def midi(self, name=""):
        """Format 1, 48 ticks per quarter note."""
        raw = name.encode("ascii", "replace")[:127]
        first = [(0, 0, b"\xFF\x03" + bytes([len(raw)]) + raw)] + self.tempos
        chunks = [track_chunk(first)]
        chunks += [track_chunk(track.events) for track in self.tracks]
        return b"MThd" + struct.pack(">IHHH", 6, 1, len(chunks), 48) \
            + b"".join(chunks)

    def summary(self):
        out = {"tracks": len(self.tracks),
               "notes": sum(t.notes for t in self.tracks),
               "ticks": max(t.tick for t in self.tracks),
               "programs": sorted(self.programs)}
        loops = {str(t.number): list(t.loop) for t in self.tracks if t.loop}
        if loops:
            out["loops"] = loops
        out.update(self.notes)
        return out


def variable_length(value):
    out = [value & 0x7F]
    while value > 0x7F:
        value >>= 7
        out.append(value & 0x7F | 0x80)
    return bytes(reversed(out))


def track_chunk(events):
    out, now = bytearray(), 0
    for tick, _, content in sorted(events, key=lambda e: e[:2]):
        out += variable_length(tick - now) + content
        now = tick
    out += b"\0\xFF\x2F\0"
    return b"MTrk" + struct.pack(">I", len(out)) + bytes(out)


def sequence_data(data):
    """Commands of a sequence file."""
    at = body(data, b"SSEQ")
    return data[struct.unpack_from("<I", data, at + 8)[0]:]


def sequence_archive(data):
    """(commands, [record or None]) of a sequence archive file. A record is
    (offset, bank, volume, channel priority, player priority, player)."""
    at = body(data, b"SSAR")
    start, count = struct.unpack_from("<2I", data, at + 8)
    records = [struct.unpack_from("<IHBBBBxx", data, at + 16 + 12 * i)
               for i in range(count)]
    return data[start:], [r if r[0] != 0xFFFFFFFF else None for r in records]


# -- jobs --------------------------------------------------------------------

ARCHIVE = None
OUT = ""
RECORD = ("bank", "volume", "channel priority", "player priority", "player")


def write(path, content):
    path = os.path.join(OUT, path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(content)


def write_json(path, content):
    write(path, json.dumps(content, indent=1).encode("ascii"))


def do_sequence(index):
    file, *values = ARCHIVE.record(0, index, "<HxxHBBBB")
    name = ARCHIVE.name(0, index)
    sequence = Sequence(sequence_data(ARCHIVE.file(file)))
    write("sequences/%s.mid" % name, sequence.midi(name))
    return {"kind": "sequence", "index": index, "name": name, "file": file,
            **dict(zip(RECORD, values)),
            "bank name": ARCHIVE.name(2, values[0]), **sequence.summary()}


def do_sequence_archive(index):
    file, = ARCHIVE.record(1, index, "<I")
    name = ARCHIVE.name(1, index)
    data, records = sequence_archive(ARCHIVE.file(file))
    names = ARCHIVE.inner.get(index, [])
    entries, failed = [], {}
    for i, record in enumerate(records):
        inner = names[i] if i < len(names) and names[i] else "%04d" % i
        if record is None:
            entries.append({"index": i, "name": inner, "empty": True})
            continue
        at, *values = record
        entry = {"index": i, "name": inner, "offset": at,
                 **dict(zip(RECORD, values))}
        try:
            sequence = Sequence(data, at)
            write("effects/%s/%03d_%s.mid" % (name, i, inner),
                  sequence.midi(inner))
            entry.update(sequence.summary())
        except (FormatError, IndexError) as error:
            failed["%s/%s" % (name, inner)] = str(error)
        entries.append(entry)
    return {"kind": "sequence archive", "index": index, "name": name,
            "file": file, "sequences": entries, "failed": failed}


def do_bank(index):
    file, *archives = ARCHIVE.record(2, index, "<I4H")
    name = ARCHIVE.name(2, index)
    bank = read_bank(ARCHIVE.file(file))
    slots = [None if a == 0xFFFF else ARCHIVE.name(3, a) for a in archives]
    missing = []
    for slot, wave in sorted(bank_waves(bank)):
        if slot > 3 or archives[slot] == 0xFFFF:
            missing.append([slot, wave])
        else:
            source, = ARCHIVE.record(3, archives[slot], "<I")
            if wave >= struct.unpack_from("<I", ARCHIVE.file(source & 0xFFFFFF),
                                          0x38)[0]:
                missing.append([slot, wave])
    write_json("banks/%s.json" % name, {
        "index": index, "file": file, "wave archives": slots,
        "waves not in the archives": missing, "instruments": bank})
    return {"kind": "bank", "index": index, "name": name, "file": file,
            "wave archives": slots, "archive numbers": archives,
            "instruments": sum(i is not None for i in bank),
            "plays": sorted(bank_waves(bank)),
            "waves not in the archives": missing}


def do_wave_archive(index):
    value, = ARCHIVE.record(3, index, "<I")
    name = ARCHIVE.name(3, index)
    waves = []
    for i, data in enumerate(read_wave_archive(ARCHIVE.file(
            value & 0xFFFFFF))):
        wave = read_wave(data)
        write("waves/%s/%03d.wav" % (name, i), wav_file(wave))
        waves.append({"kind": wave.kind, "rate": wave.rate,
                      "samples": len(wave.samples) * 8 // wave.bits,
                      "loop": wave.loop})
    return {"kind": "wave archive", "index": index, "name": name,
            "file": value & 0xFFFFFF, "flags": value >> 24, "waves": waves}


def do_stream(index):
    raise FormatError("streams are not supported: no known release has one")


def _run(job):
    function, index = job
    try:
        return function.__name__, index, function(index), None
    except Exception:
        return function.__name__, index, None, traceback.format_exc()


def leads(done):
    """What nothing inside the archive refers to."""
    banks = {r["index"]: r for r in done if r["kind"] == "bank"}
    waves = {r["index"]: r for r in done if r["kind"] == "wave archive"}
    used = set()
    for record in done:
        if record["kind"] == "sequence":
            used.add(record["bank"])
        elif record["kind"] == "sequence archive":
            used.update(e["bank"] for e in record["sequences"]
                        if "bank" in e)
    played = collections.defaultdict(set)
    for bank in banks.values():
        for slot, wave in bank["plays"]:
            if slot < 4:
                played[bank["archive numbers"][slot]].add(wave)
    return {
        "banks no sequence names": [banks[i]["name"] for i in sorted(banks)
                                    if i not in used],
        "waves no bank plays": {
            waves[i]["name"]: sorted(set(range(len(waves[i]["waves"])))
                                     - played[i])
            for i in sorted(waves)
            if set(range(len(waves[i]["waves"]))) - played[i]},
        "sequences without notes": [
            r["name"] for r in done if r["kind"] == "sequence"
            and not r["notes"]] + [
            "%s/%s" % (r["name"], e["name"]) for r in done
            if r["kind"] == "sequence archive" for e in r["sequences"]
            if not e.get("notes")]}


def extract(data, out, only="", workers=None):
    """Returns (list of results, {name: error})."""
    global ARCHIVE, OUT
    ARCHIVE, OUT = Archive(data), out
    os.makedirs(out, exist_ok=True)
    jobs = [(function, i)
            for kind, function in ((3, do_wave_archive),
                                   (1, do_sequence_archive),
                                   (0, do_sequence), (2, do_bank),
                                   (7, do_stream))
            for i, at in enumerate(ARCHIVE.records[kind])
            if at and only in ARCHIVE.name(kind, i)]
    done, errors = [], {}
    with multiprocessing.get_context("fork").Pool(workers) as pool:
        for name, index, result, error in pool.imap_unordered(_run, jobs):
            if error:
                errors["%s %d" % (name[3:].replace("_", " "), index)] = error
            else:
                done.append(result)
                errors.update(result.pop("failed", {}))
    done.sort(key=lambda r: (KINDS.index(r["kind"]), r["index"]))
    lists = collections.defaultdict(list)
    for result in done:
        lists[result["kind"]].append(result)
    lists["player"] = [
        {"index": i, "name": ARCHIVE.name(4, i),
         "sequences at once": ARCHIVE.record(4, i, "<I")[0] & 0xFF,
         "heap": ARCHIVE.record(4, i, "<2I")[1]}
        for i, at in enumerate(ARCHIVE.records[4]) if at]
    members = {0: 0, 1: 2, 2: 3, 3: 1}      # type in a group -> kind
    for i, at in enumerate(ARCHIVE.records[5]):
        if at:
            at += ARCHIVE.info
            lists["group"].append({
                "index": i, "name": ARCHIVE.name(5, i), "loads": [
                    {"kind": KINDS[members[kind]], "flags": flags,
                     "name": ARCHIVE.name(members[kind], number)}
                    for kind, flags, number in struct.iter_unpack(
                        "<BBxxI", data[at + 4:at + 4 + 8 * ARCHIVE.word(at)])]
            })
    if not only:
        lists["nothing refers to"] = leads(done)
    write_json("archive.json", lists)
    return done, errors


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("rom")
    parser.add_argument("--out", help="default: build/assets/<release>/sound")
    parser.add_argument("--only", default="", metavar="SUBSTRING",
                        help="only entries whose name contains this")
    parser.add_argument("--jobs", type=int, help="worker processes")
    options = parser.parse_args()
    with open(options.rom, "rb") as f:
        data = f.read()
    release = releases.identify(data)
    out = options.out or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "build", "assets", release or "unknown", "sound")
    rom = ndsrom.Rom(data)
    files = [i for i, name in rom.names().items() if name.endswith(".sdat")]
    if len(files) != 1:
        print("%d sound archives in the image" % len(files), file=sys.stderr)
        return 1
    done, errors = extract(rom.file(files[0]), out, options.only,
                           options.jobs)
    for name, error in sorted(errors.items()):
        print("FAILED %s: %s" % (name, error.strip().splitlines()[-1]),
              file=sys.stderr)
    kinds = collections.Counter(r["kind"] for r in done)
    print("%s: %d entries done, %d failed -> %s" % (
        release or "unknown release", len(done), len(errors), out))
    print("  %d sequences, %d effects in %d archives, %d banks, "
          "%d waves in %d archives" % (
              kinds["sequence"],
              sum(not e.get("empty") for r in done
                  for e in r.get("sequences", ())),
              kinds["sequence archive"], kinds["bank"],
              sum(len(r.get("waves", ())) for r in done),
              kinds["wave archive"]))
    if not done:
        print("nothing matches", file=sys.stderr)
    return 1 if errors or not done else 0


if __name__ == "__main__":
    sys.exit(main())
