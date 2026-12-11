"""Conduct a MIDI file with the trackpad, then save the tempo you conducted.

    python conduct.py song.mid [-o tempo.json] [--unit 1.5] [--start 16] [--end 64]

Each beat is the bottom of a bounce: move down, then up. Your first beat is the preparatory beat; the music starts
on your second. Space: auto mode, the music plays on by itself (and back). It saves to song.tempo.json and closes
when the song (or the end beat) ends, or saves when you quit (Esc).

--detach (used by the MuseScore plugin): start as a separate process and return at once, so the caller isn't tied
to it in any way. Whoever needs the result waits for the json file.
"""
import argparse
import os
import subprocess
import sys

if "--detach" in sys.argv:
    subprocess.Popen([sys.executable, os.path.abspath(__file__)] + [a for a in sys.argv[1:] if a != "--detach"],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True,
                     creationflags=getattr(subprocess, "DETACHED_PROCESS", 0)
                     | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    sys.exit()

os.environ["KIVY_NO_ARGS"] = "1"  # kivy would read our command-line flags otherwise
from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.graphics import Color, Line
from kivy.uix.label import Label
from kivy.uix.widget import Widget
import numpy as np

from conductor import Conductor
from smooth import smooth_file
from sound import AudioOut
from tracker import Tracker, Wand

BEAT_RING = 0.4  # sec a beat's ring takes to grow and fade


class ConductWidget(Widget):
    def __init__(self, conductor, out_path):
        super().__init__()
        self.conductor, self.out_path = conductor, out_path
        self.audio = AudioOut(conductor.generate)
        conductor.on_beat = self.on_beat  # called from generate, so on this (kivy's) thread
        self.tracker = Tracker()
        self.time = 0.0
        self.cursor = (0, 0)
        self.saved = False

        self.wand = Wand()
        self.canvas.add(self.wand)
        self.ring_color, self.ring = Color(0.9, 0.7, 0.2, 0), Line(width=2)  # where the hand made the last beat
        self.canvas.add(self.ring_color)
        self.canvas.add(self.ring)
        self.ring_pos, self.ring_time = (0, 0), -BEAT_RING
        self.label = Label(halign="left", valign="top", font_size="16sp")
        self.add_widget(self.label)

        Window.bind(mouse_pos=self.on_mouse_pos, on_key_down=self.on_key_down)
        Clock.schedule_interval(self.on_update, 0)

    def on_mouse_pos(self, window, pos):
        self.cursor = pos
        self.tracker.update(*pos, self.time)
        self.wand.add_point(*pos, self.time)

    def on_key_down(self, window, key, scancode, codepoint, modifiers):
        if key == 32:  # space
            self.conductor.set_auto(not self.conductor.auto)

    def on_beat(self):
        self.ring_pos, self.ring_time = self.cursor, self.time

    def on_update(self, dt):
        c = self.conductor
        self.time += dt
        c.velocity = np.asarray(self.tracker.speed(self.time), dtype=float)
        self.audio.update()
        self.wand.on_update(self.time)
        age = (self.time - self.ring_time)/BEAT_RING
        self.ring_color.a = max(0.0, 1 - age)
        self.ring.circle = (*self.ring_pos, 10 + 40*min(age, 1))
        if c.done and not self.saved:
            self.save()
            Clock.schedule_once(lambda dt: App.get_running_app().stop(), 1.5)  # let the last notes ring

        self.label.size = self.label.text_size = (Window.width - 20, Window.height - 20)
        self.label.pos = (10, 10)
        self.label.text = (f"beat {max(c.beat, 0)*c.unit:.1f} (quarter notes)   tempo {60*c.tempo*c.unit:.0f} quarters/min"
                           + ("   AUTO" if c.auto else "") + "\n"
                           + (f"saved {self.out_path}" if self.saved else
                              "beat = bottom of a bounce. first beat prepares, the music starts on the second.\n"
                              "Space: auto mode on/off. Esc: save and quit"))

    def save(self):
        if self.conductor.log:
            self.conductor.save(self.out_path)
            print("saved", self.out_path, "with", len(smooth_file(self.out_path)), "tempo markers")
        self.saved = True


class ConductApp(App):
    def __init__(self, args):
        super().__init__()
        self.args = args

    def build(self):
        self.title = f"conduct {os.path.basename(self.args.midi)}"
        self.widget = ConductWidget(Conductor(self.args.midi, self.args.unit, self.args.start, self.args.end), self.args.out)
        return self.widget

    def on_stop(self):
        if not self.widget.saved:
            self.widget.save()
        self.widget.audio.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="conduct a MIDI file and save the tempo you conducted")
    parser.add_argument("midi")
    parser.add_argument("-o", "--out", help="json to write (default: next to the midi, .tempo.json)")
    parser.add_argument("--unit", type=float, default=1.0,
                        help="quarter notes per conducted beat: 1 for x/4, 1.5 for 6/8 in 2, 2 for cut time")
    parser.add_argument("--start", type=int, default=0, help="conducted beat to start from (from 0)")
    parser.add_argument("--end", type=int, help="conducted beat to stop at (default: the song's end)")
    args = parser.parse_args()
    args.out = args.out or os.path.splitext(args.midi)[0] + ".tempo.json"
    ConductApp(args).run()
