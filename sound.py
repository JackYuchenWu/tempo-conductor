"""Audio output on SDL (the copy kivy ships) and a MIDI synth on pyfluidsynth. Windows only."""
import ctypes
import json
import os
import pathlib
import sys
from urllib.request import urlretrieve

from kivy_deps.sdl2 import dep_bins

# install.ps1 writes config.json: the FluidSynth library folder and MuseScore's soundfont
CONFIG = pathlib.Path(__file__).with_name("config.json")
config = json.loads(CONFIG.read_text()) if CONFIG.exists() else {}
# PATH is where pyfluidsynth looks for the library, add_dll_directory where windows finds what it needs.
# Without config.json, a conda env's own copy (found only when the env is activated, not when MuseScore starts python)
for folder in [config["fluidsynth"]] if config else [sys.prefix, os.path.join(sys.prefix, "Library", "bin")]:
    if os.path.isdir(folder):
        os.environ["PATH"] = folder + os.pathsep + os.environ["PATH"]
        os.add_dll_directory(folder)
import fluidsynth

SAMPLE_RATE = 44100
AHEAD = 2048  # frames kept queued: smaller is less latency, but risks gaps when a frame runs long
SOUNDFONT_URL = "https://ftp.osuosl.org/pub/musescore/soundfont/MuseScore_General/MuseScore_General.sf2"
SOUNDFONT = pathlib.Path.home() / ".tempo-conductor" / "MuseScore_General.sf2"

sdl = ctypes.CDLL(os.path.join(dep_bins[0], "SDL2.dll"))


class Spec(ctypes.Structure):  # SDL_AudioSpec
    _fields_ = [("freq", ctypes.c_int), ("format", ctypes.c_uint16), ("channels", ctypes.c_uint8),
                ("silence", ctypes.c_uint8), ("samples", ctypes.c_uint16), ("padding", ctypes.c_uint16),
                ("size", ctypes.c_uint32), ("callback", ctypes.c_void_p), ("userdata", ctypes.c_void_p)]


class AudioOut:
    """Stereo 16-bit output on the default device. update() must be called often (every frame): it asks
    generate(num_frames) for enough frames to keep AHEAD queued, so generate runs on the caller's thread."""

    def __init__(self, generate):
        self.generate = generate
        sdl.SDL_InitSubSystem(0x10)  # SDL_INIT_AUDIO
        self.dev = sdl.SDL_OpenAudioDevice(None, 0, ctypes.byref(Spec(SAMPLE_RATE, 0x8010, 2, 0, 512)), None, 0)  # S16
        sdl.SDL_PauseAudioDevice(self.dev, 0)

    def update(self):
        num_frames = AHEAD - sdl.SDL_GetQueuedAudioSize(self.dev) // 4
        if num_frames > 0:
            data = self.generate(num_frames).tobytes()
            sdl.SDL_QueueAudio(self.dev, data, len(data))

    def close(self):
        sdl.SDL_CloseAudioDevice(self.dev)


class Synth(fluidsynth.Synth):
    """FluidSynth with the MuseScore General soundfont, on 256 channels (16 per MIDI port)."""

    def __init__(self, gain=0.6):
        super().__init__(gain, samplerate=SAMPLE_RATE, channels=256)
        self.sfid = self.sfload(str(config.get("soundfont") or soundfont()))

    def program(self, chan, bank, preset):
        self.program_select(chan, self.sfid, bank, preset)


# the soundfont's path, downloaded the first time (~200 MB)
def soundfont():
    if not SOUNDFONT.exists():
        SOUNDFONT.parent.mkdir(parents=True, exist_ok=True)
        tmp = SOUNDFONT.with_suffix(".tmp")  # renamed when done, so a stopped download leaves no broken file
        urlretrieve(SOUNDFONT_URL, tmp, lambda n, size, total: print(f"downloading soundfont {100*n*size//total}%", end="\r"))
        os.replace(tmp, SOUNDFONT)
    return SOUNDFONT
