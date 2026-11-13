"""Optional CRT sounds: a power-on thunk and a faint looping tube hum.

Sounds are synthesised once into small WAV files (no audio assets, no extra
libraries) and played with Windows' built-in ``winsound``. Everything is a
silent no-op on other systems or if audio fails.
"""
from __future__ import annotations

import math
import os
import random
import struct
import wave
from pathlib import Path

try:
    import winsound
except ImportError:  # not Windows
    winsound = None

RATE = 22050


def _sound_dir():
    base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    return base / "LSHDataBank" / "sounds"


def _write(path, samples):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(RATE)
        handle.writeframes(b"".join(
            struct.pack("<h", max(-32767, min(32767, int(value * 32767)))) for value in samples
        ))


def power_on_samples():
    """Relay click + low degauss thump + rising flyback whine (~0.7 s)."""
    noise = random.Random(84)
    total = int(RATE * 0.7)
    samples = []
    for index in range(total):
        t = index / RATE
        click = (noise.uniform(-1, 1) * math.exp(-t * 90)) * 0.55
        thump = math.sin(2 * math.pi * (55 - 25 * t) * t) * math.exp(-t * 7) * 0.6
        whine_freq = 2400 + 5200 * min(1.0, t / 0.55)
        whine = math.sin(2 * math.pi * whine_freq * t) * 0.05 * min(1.0, t * 6) * math.exp(-max(0.0, t - 0.45) * 9)
        samples.append(click + thump + whine)
    return samples


def hum_samples():
    """One second of 60 Hz mains hum + harmonics; loops seamlessly."""
    samples = []
    for index in range(RATE):
        t = index / RATE
        value = (
            math.sin(2 * math.pi * 60 * t) * 0.035
            + math.sin(2 * math.pi * 120 * t) * 0.025
            + math.sin(2 * math.pi * 180 * t) * 0.01
        )
        samples.append(value)
    return samples


def turn_alert_samples():
    """Two short terminal beeps (low, high) for "your turn" (~0.4 s)."""
    samples = []
    for frequency, length in ((880, 0.12), (0, 0.06), (1320, 0.16)):
        count = int(RATE * length)
        for index in range(count):
            t = index / RATE
            envelope = min(1.0, index / 120) * min(1.0, (count - index) / 300)
            tone = math.sin(2 * math.pi * frequency * t) if frequency else 0.0
            # A little odd harmonic gives it the hard-edged terminal sound.
            tone += 0.3 * math.sin(2 * math.pi * frequency * 3 * t) if frequency else 0.0
            samples.append(tone * 0.22 * envelope)
    return samples


class CRTSounds:
    def __init__(self):
        self.available = winsound is not None
        self.humming = False
        self._files = {}

    def _file(self, name, builder):
        if name not in self._files:
            path = _sound_dir() / f"{name}.wav"
            if not path.is_file():
                _write(path, builder())
            self._files[name] = path
        return str(self._files[name])

    def _play(self, path, loop=False):
        if not self.available:
            return False
        flags = winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT
        if loop:
            flags |= winsound.SND_LOOP
        try:
            winsound.PlaySound(path, flags)
            return True
        except (RuntimeError, OSError):
            self.available = False
            return False

    def power_on(self):
        self.humming = False
        try:
            return self._play(self._file("crt_power_on", power_on_samples))
        except OSError:
            return False

    def your_turn(self):
        """Play the turn beep. Returns True when the hum was running (Windows
        plays one sound at a time, so the caller restarts it afterwards)."""
        was_humming = self.humming
        self.humming = False
        try:
            self._play(self._file("turn_alert", turn_alert_samples))
        except OSError:
            pass
        return was_humming

    def start_hum(self):
        try:
            self.humming = self._play(self._file("crt_hum", hum_samples), loop=True)
        except OSError:
            self.humming = False
        return self.humming

    def stop(self):
        self.humming = False
        if self.available:
            try:
                winsound.PlaySound(None, 0)
            except (RuntimeError, OSError):
                pass
