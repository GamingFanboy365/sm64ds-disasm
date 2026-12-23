"""Tests of the sound tool on a made-up sound archive."""

import io
import json
import os
import struct
import sys
import tempfile
import unittest
import wave

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "tools"))

import sound    # noqa: E402


def file(magic, body):
    return magic + struct.pack("<2H I 2H", 0xFEFF, 0x100, 24 + len(body), 16,
                               1) + b"DATA" + struct.pack(
                                   "<I", len(body) + 8) + body


def sample(kind, data, loop=None, rate=8000):
    start = loop or 0
    return struct.pack("<BBHHHI", kind, loop is not None, rate,
                       16756991 // rate, start,
                       len(data) // 4 - start) + data


def wave_archive(samples):
    at, starts, body = 0x3C + 4 * len(samples), [], b""
    for data in samples:
        starts.append(at + len(body))
        body += data
    return file(b"SWAR", bytes(32) + struct.pack(
        "<%dI" % (len(samples) + 1), len(samples), *starts) + body)


def table(offsets):
    return struct.pack("<%dI" % (len(offsets) + 1), len(offsets), *offsets)


def archive(sequence, effects, bank, waves):
    """One sequence, one archive with one effect, one bank and one wave
    archive, all with names."""
    files = [sequence, effects, bank, waves]
    records = [struct.pack("<IHBBBBH", 0, 0, 100, 64, 64, 0, 0),
               struct.pack("<I", 1),
               struct.pack("<I4H", 2, 0, 0xFFFF, 0xFFFF, 0xFFFF),
               struct.pack("<I", 3),
               struct.pack("<2I", 1, 0x100),
               struct.pack("<I2BHI", 1, 0, 7, 0, 0)]
    info, tables, at = b"", [], 0x40
    for record in records:
        tables.append(at)
        info += table([at + 8]) + record
        at += 8 + len(record)
    tables += [at, at]
    info += table([])
    info = b"INFO" + struct.pack("<I", 0x40 + len(info)) + struct.pack(
        "<8I", *tables) + bytes(24) + info

    names = b"SONG\0EFFECTS\0BEEP\0BANK\0WAVES\0PLAYER\0GROUP\0"
    start = 0x40 + 8 * 5 + 12 + 8 + 4 + 4       # tables, then the names
    place = {n: start + names.index(n.encode() + b"\0") for n in
             ("SONG", "EFFECTS", "BEEP", "BANK", "WAVES", "PLAYER", "GROUP")}
    symbols, tables, at = b"", [], 0x40
    for name in ("SONG", "EFFECTS", "BANK", "WAVES", "PLAYER", "GROUP"):
        tables.append(at)
        if name == "EFFECTS":
            symbols += struct.pack("<3I", 1, place[name], at + 12)
            symbols += table([place["BEEP"]])
            at += 20
        else:
            symbols += table([place[name]])
            at += 8
    tables += [at, at]
    symbols += table([]) + bytes(4)
    assert 0x40 + len(symbols) == start
    symbols += names + b"\0" * (-len(names) % 4)
    symbols = b"SYMB" + struct.pack("<I", 0x40 + len(symbols)) + struct.pack(
        "<8I", *tables) + bytes(24) + symbols

    blocks = [symbols, info]
    where = [0x40, 0x40 + len(symbols)]
    fat_at = where[1] + len(info)
    at = fat_at + 12 + 16 * len(files) + 12
    fat, image = b"", b""
    for data in files:
        fat += struct.pack("<4I", at + len(image), len(data), 0, 0)
        image += data + b"\0" * (-len(data) % 4)
    blocks.append(b"FAT " + struct.pack("<2I", 12 + len(fat), len(files))
                  + fat)
    blocks.append(b"FILE" + struct.pack("<2I", 12 + len(image), len(files))
                  + image)
    where += [fat_at, at - 12]
    head = b"SDAT" + struct.pack("<2HI2H", 0xFEFF, 0x100, 0, 0x40, 4)
    for a, block in zip(where, blocks):
        head += struct.pack("<2I", a, len(block))
    return head + bytes(16) + b"".join(blocks)


def sequence(commands):
    return file(b"SSEQ", struct.pack("<I", 0x1C) + commands)


def events(midi, number):
    """[(tick, bytes)] of a track of a MIDI file, without the end event."""
    at = 14
    for _ in range(number):
        at += 8 + struct.unpack_from(">I", midi, at + 4)[0]
    end = at + 8 + struct.unpack_from(">I", midi, at + 4)[0]
    at, tick, out = at + 8, 0, []
    while at < end:
        delta = 0
        while True:
            byte = midi[at]
            at += 1
            delta = delta << 7 | byte & 127
            if byte < 128:
                break
        tick += delta
        size = 3 + midi[at + 2] if midi[at] == 0xFF else \
            2 if midi[at] >> 4 in (12, 13) else 3
        out.append((tick, midi[at:at + size]))
        at += size
    assert out.pop()[1] == b"\xff\x2f\0"
    return out


class Waves(unittest.TestCase):
    def test_pcm(self):
        got = sound.read_wave(sample(0, bytes([0, 127, 128, 255]) * 2, 1))
        self.assertEqual((got.bits, got.samples[:4], got.loop),
                         (8, b"\x80\xff\x00\x7f", (4, 8)))
        got = sound.read_wave(sample(1, struct.pack("<4h", 1, -2, 3, -4)))
        self.assertEqual((got.bits, got.loop, len(got.samples)),
                         (16, None, 8))

    def test_adpcm(self):
        # Nibbles 0, 0, 7: +0 and +0 at the smallest step, then 7/8 + 1/8.
        got = sound.adpcm(struct.pack("<hH", 100, 0) + b"\x00\x07\x80\x00")
        self.assertEqual(list(got[:4]), [100, 100, 111, 113])
        self.assertEqual(got[5], got[4] - 1)
        loud = sound.adpcm(struct.pack("<hH", 32000, 88) + b"\x77" * 4)
        self.assertEqual(max(loud), 32767)
        loud = sound.adpcm(struct.pack("<hH", -32000, 88) + b"\xff" * 4)
        self.assertEqual(min(loud), -32767)

    def test_adpcm_loop(self):
        got = sound.read_wave(sample(2, bytes(16), 2))
        self.assertEqual((got.loop, len(got.samples)), ((8, 24), 48))

    def test_wav(self):
        data = sound.wav_file(sound.read_wave(sample(2, bytes(12), 1)))
        with wave.open(io.BytesIO(data)) as f:
            self.assertEqual((f.getframerate(), f.getnframes(),
                              f.getsampwidth()), (8000, 16, 2))
        at = data.index(b"smpl") + 8
        self.assertEqual(struct.unpack_from("<2I", data, at + 44), (0, 15))
        self.assertEqual(struct.unpack_from("<I", data, 4)[0], len(data) - 8)

    def test_broken(self):
        with self.assertRaises(sound.FormatError):
            sound.read_wave(sample(1, bytes(16))[:-4])
        with self.assertRaises(sound.FormatError):
            sound.read_wave(sample(5, bytes(16)))
        with self.assertRaises(sound.FormatError):
            sound.read_wave_archive(file(b"SBNK", bytes(64)))


def bank_file():
    note = struct.pack("<2H6B", 4, 1, 60, 127, 126, 125, 124, 64)
    sounds = [(1, note), (16, bytes([60, 61]) + (b"\1\0" + note) * 2),
              (17, bytes([63, 127]) + bytes(6) + (b"\1\0" + note) * 2),
              (2, note), (0, b"")]
    body, at = b"", 0x3C + 4 * len(sounds)
    entries = []
    for kind, data in sounds:
        entries.append(kind | (at + len(body)) << 8 if kind else 0)
        body += data
    return file(b"SBNK", bytes(32) + table(entries) + body)


class Banks(unittest.TestCase):
    def test_kinds(self):
        one, drums, ranges, pulse, none = sound.read_bank(bank_file())
        self.assertEqual((one["wave"], one["archive"], one["key"],
                          one["pan"]), (4, 1, 60, 64))
        self.assertEqual([(s["low"], s["high"]) for s in drums["sounds"]],
                         [(60, 60), (61, 61)])
        self.assertEqual([(s["low"], s["high"]) for s in ranges["sounds"]],
                         [(0, 63), (64, 127)])
        self.assertEqual((pulse["kind"], pulse["duty"], none),
                         ("pulse", 4, None))
        self.assertEqual(sound.bank_waves(sound.read_bank(bank_file())),
                         {(1, 4)})


class Sequences(unittest.TestCase):
    def play(self, commands):
        return sound.Sequence(commands)

    def test_notes(self):
        midi = self.play(b"\xe1\x78\x00" b"\x81\x05" b"\x3c\x64\x18"
                         b"\x3e\x64\x81\x00" b"\xff").midi("x")
        self.assertEqual(midi[:14], b"MThd\0\0\0\6\0\1\0\2\0\x30")
        self.assertEqual(events(midi, 0), [
            (0, b"\xff\3\1x"), (0, b"\xff\x51\3\x07\xa1\x20")])
        self.assertEqual(events(midi, 1), [
            (0, b"\xc0\5"), (0, b"\x90\x3c\x64"), (24, b"\x80\x3c\0"),
            (24, b"\x90\x3e\x64"), (152, b"\x80\x3e\0")])

    def test_tracks_and_rests(self):
        # Track 1 starts behind the first track's end; notes do not wait.
        song = self.play(b"\xfe\3\0" b"\x93\1\x10\0\0" b"\xc7\0"
                         b"\x80\x0c" b"\x3c\x7f\6" b"\xff"
                         b"\x40\x7f\6" b"\xff")
        self.assertEqual([t.number for t in song.tracks], [0, 1])
        self.assertEqual(events(song.midi(), 1)[0],
                         (12, b"\x90\x3c\x7f"))
        self.assertEqual(events(song.midi(), 2)[0], (0, b"\x91\x40\x7f"))

    def test_endless_loop(self):
        song = self.play(b"\x80\5" b"\x3c\x7f\x0a" b"\x94\2\0\0")
        self.assertEqual(song.summary()["loops"], {"0": [5, 15]})
        self.assertIn((5, b"\xff\6\x09loopStart"), events(song.midi(), 1))
        self.assertIn((15, b"\xff\6\x07loopEnd"), events(song.midi(), 1))

    def test_calls_and_counted_loops(self):
        song = self.play(b"\xd4\3" b"\x95\x08\0\0" b"\xfc" b"\xff"
                         b"\x3c\x7f\4" b"\xfd")
        self.assertEqual((song.summary()["notes"], song.summary()["ticks"]),
                         (3, 12))

    def test_variables(self):
        # var 0 = 7; if var 0 >= 9 (no) the note is skipped; the next note
        # is as long as the variable.
        song = self.play(b"\xb0\0\7\0" b"\xb9\0\x09\0" b"\xa2\x3c\x7f\4"
                         b"\xa1\x3e\x7f\0" b"\xa0\x3e\x7f\2\0\4\0" b"\xff")
        self.assertEqual((song.summary()["notes"], song.summary()["ticks"]),
                         (2, 10))

    def test_broken(self):
        for commands in (b"\xf0\0", b"\xfd", b"\xfc", b"\xbf\0\0\0"):
            with self.assertRaises(sound.FormatError):
                self.play(commands)


class Whole(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out = folder.name

    def build(self, effect=b"\x3c\x7f\0\xff"):
        effects = file(b"SSAR", struct.pack("<2I", 0x2C, 1) + struct.pack(
            "<IHBBBBH", 0, 0, 127, 64, 64, 3, 0) + effect)
        return archive(sequence(b"\x3c\x7f\6\xff"), effects, bank_file(),
                       wave_archive([sample(1, bytes(16)),
                                     sample(2, bytes(16), 1)]))

    def test_extract(self):
        done, errors = sound.extract(self.build(), self.out, workers=1)
        self.assertEqual(errors, {})
        self.assertEqual([r["name"] for r in done],
                         ["SONG", "EFFECTS", "BANK", "WAVES"])
        for name in ("sequences/SONG.mid", "effects/EFFECTS/000_BEEP.mid",
                     "banks/BANK.json", "waves/WAVES/001.wav"):
            self.assertTrue(os.path.exists(os.path.join(self.out, name)), name)
        with open(os.path.join(self.out, "archive.json")) as f:
            lists = json.load(f)
        self.assertEqual(lists["group"][0]["loads"][0]["name"], "SONG")
        self.assertEqual(lists["player"][0]["heap"], 0x100)
        # The bank plays wave 4 of its second archive, and it has none.
        self.assertEqual(lists["bank"][0]["waves not in the archives"],
                         [[1, 4]])
        self.assertEqual(lists["nothing refers to"]["waves no bank plays"],
                         {"WAVES": [0, 1]})

    def test_failures_are_reported(self):
        done, errors = sound.extract(self.build(b"\xf0\xff"), self.out,
                                     workers=1)
        self.assertEqual(list(errors), ["EFFECTS/BEEP"])
        self.assertEqual(len(done), 4)


if __name__ == "__main__":
    unittest.main()
