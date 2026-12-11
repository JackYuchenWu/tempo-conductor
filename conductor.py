"""Plays a MIDI file at the tempo the hand conducts, and logs when the music reached each beat.
The beat detection and tempo following are concert-master's audio.py MidiPlayer ("realistic" mode), without the game.

A "beat" here is a conducted beat: `unit` quarter notes (1 for x/4, 1.5 for 6/8 in 2, 2 for cut time).
"""
import json
import math
from bisect import bisect_left

import mido
import numpy as np

from sound import SAMPLE_RATE, Synth

# beat detection: a beat is the bottom of the hand's bounce, where it turns from going down to going up
SMOOTH = 0.03       # sec: low-pass on the raw hand velocity
DOWN_SPEED = 150.0  # px/sec: a beat arms once the hand goes down this fast ...
DOWN_TIME = 0.08    # sec: ... for this long (a shake goes down for <0.1 s)
REFRACTORY = 0.1    # beats: no new beat this soon after the last
# tempo: set once per beat, from the time between beats
TEMPO_BLEND = 0.5   # 1 = use only the last beat's duration, smaller = average over more beats
MAX_CHANGE = 1.3    # one beat can change the tempo by at most this factor (so a pause isn't a tempo)
LAG = 0.2           # sec the music reaches each beat after the hand does (like a real orchestra)
# mid-beat checkpoint: at the top of the rebound, re-estimate this beat's length
CHECK_WEIGHT = 0.5  # weight of the checkpoint's estimate vs the tempo's (0 = checkpoint off)
CHECK_BLEND = 0.1   # how fast the learned position of the checkpoint in the beat follows the latest beats
# auto mode (set_auto): the music plays on by itself, following the score's tempo changes
AUTO_BLEND = 0.0    # per beat: how fast auto's tempo drifts to the score's (0 = keep the conducted tempo)


class Conductor:
    # play from conducted beat start to end (None: the song's end)
    def __init__(self, path, unit=1.0, start=0, end=None):
        mid = mido.MidiFile(path)
        self.unit = unit
        self.events = load_events(mid, unit)                     # sorted (beat, channel, msg)
        self.tempo_beats, self.tempo_bpms = load_tempos(mid, unit)  # the score's tempo map, in beats per minute
        self.synth = Synth()
        self.synth.set_reverb(roomsize=0.8, damping=0.3, width=1.0, level=0.8)  # concert hall
        self.on_beat = None   # called with no arguments when the hand makes a beat
        self.start, self.end = start, end

        # playhead
        self.idx = bisect_left([beat for beat, _, _ in self.events], start)  # next event to send
        for _, chan, msg in self.events[:self.idx]:  # instruments and volumes before start, without the notes
            if msg.type not in ("note_on", "note_off"):
                self._send(chan, msg)
        self.beat = start - 1.0  # in beats. starts one silent beat before start
        self.time = 0.0       # sec of audio played
        self.rate = 0.0       # playhead speed, beats/sec
        self.bpm = self.midi_bpm(start)   # the score's tempo at the playhead
        self.tempo = self.bpm/60          # beats/sec: the score's until the hand sets it
        self.auto = False                 # True: the music plays on by itself, the hand's beats are ignored
        self.log = []         # (beat, sec): when the music reached each whole beat from start
        self.next_log = start
        # hand
        self.velocity = np.zeros(2)  # raw hand velocity (px/sec), set by the caller
        self.vel = np.zeros(2)       # smoothed
        self.armed = False           # going down fast enough: the next bottom is a beat
        self.rising = False          # going up fast enough that the next turn down is the top ...
        self.at_top = False          # ... which is the checkpoint, at this step
        self.down_time = 0.0         # how long the hand has been going down
        self.corner_time = -1.0      # time of the last beat
        self.hand_beat = start - 2   # number of the hand's last beat. its first is the preparatory beat start - 1
        self.last_corner_time = None
        self.check_time = None       # when this beat reached its checkpoint (None = not yet)
        self.check_frac = None       # learned: where in the beat (0-1) the checkpoint usually is

    @property
    def done(self):
        return self.idx == len(self.events) or (self.end is not None and self.beat >= self.end - 1e-6)

    # num_frames of stereo int16 audio, moving the playhead by the hand's latest velocity
    def generate(self, num_frames):
        dt = num_frames/SAMPLE_RATE
        corner_time = self._detect_beat(dt)
        if corner_time is not None and self.on_beat:
            self.on_beat()
        bpm = self.midi_bpm(self.beat)
        if self.auto:  # follow the score's tempo changes, and drift to its tempo
            self.tempo *= bpm/self.bpm
            self.rate = self.tempo = self.tempo + (bpm/60 - self.tempo) * min(1.0, AUTO_BLEND*self.tempo*dt)
        else:
            if corner_time is not None:
                self._on_beat(corner_time)
            elif self.check_time is None and self.at_top:
                self._on_checkpoint()
            self.rate = min(self.rate, max(0.0, self.hand_beat + 1 - self.beat)/dt)  # wait at the next beat for the hand
        if self.end is not None:  # stop at end
            self.rate = min(self.rate, max(0.0, self.end - self.beat)/dt)
        self.bpm = bpm

        self.beat += self.rate * dt
        self.time += dt
        while self.next_log <= self.beat + 1e-6:  # crossed whole beat next_log: when, by the speed it crossed at
            self.log.append((self.next_log, self.time - (self.beat - self.next_log)/max(self.rate, 1e-9)))
            self.next_log += 1
        while self.idx < len(self.events) and self.events[self.idx][0] <= self.beat:
            self._send(*self.events[self.idx][1:])
            self.idx += 1
        return self.synth.get_samples(num_frames)

    # the time of a beat the hand just made, or None
    def _detect_beat(self, dt):
        self.vel = self.vel + (self.velocity - self.vel) * min(1.0, dt/SMOOTH)
        vy = self.vel[1]  # kivy's y points up, so going down is vy < 0
        self.at_top = self.rising and vy < 0
        self.rising = vy > DOWN_SPEED or (self.rising and vy >= 0)
        self.down_time = self.down_time + dt if vy < 0 else 0.0
        if vy < -DOWN_SPEED and self.down_time > DOWN_TIME and self.time - self.corner_time > REFRACTORY/self.tempo:
            self.armed = True
        if not self.armed or vy < 0:
            return None
        self.armed, self.corner_time = False, self.time - SMOOTH  # undo the smoothing delay
        return self.corner_time

    # the hand made a beat at corner_time: update the tempo and the playhead speed
    def _on_beat(self, corner_time):
        self.hand_beat += 1
        if self.last_corner_time is not None:
            interval = corner_time - self.last_corner_time
            # the beat just measured may also differ from the last one by the score's tempo change
            expected = self.tempo * self.midi_bpm(self.hand_beat - 1)/self.midi_bpm(self.hand_beat - 2)
            measured = min(max(1/interval, expected/MAX_CHANGE), expected*MAX_CHANGE)
            self.tempo += (measured - self.tempo) * TEMPO_BLEND
            if self.check_time is not None:  # learn where in the beat the checkpoint was
                frac = (self.check_time - self.last_corner_time)/interval
                self.check_frac = frac if self.check_frac is None else self.check_frac + (frac - self.check_frac)*CHECK_BLEND
        self.last_corner_time, self.check_time = corner_time, None
        if self.hand_beat == self.start:  # first real beat: place the silent pickup so start sounds LAG after it
            self.beat = self.start + (self.time - corner_time - LAG) * self.tempo
        self._aim(corner_time + 1/self.tempo)  # the beat is detected a bit late, so count from it

    # start / stop auto mode. when it stops, the hand's next beat continues from the music, at auto's tempo
    def set_auto(self, auto):
        self.auto = auto
        if not auto and self.beat > self.start - 1:
            self.hand_beat, self.last_corner_time = math.floor(self.beat), None

    # top of the rebound: blend this beat's length from there with the tempo's
    def _on_checkpoint(self):
        self.check_time = self.time - SMOOTH
        if self.check_frac is None or self.last_corner_time is None:
            return
        period = (self.check_time - self.last_corner_time)/self.check_frac
        period = min(max(period, 1/(self.tempo*MAX_CHANGE)), MAX_CHANGE/self.tempo)
        self._aim(self.last_corner_time + CHECK_WEIGHT*period + (1 - CHECK_WEIGHT)/self.tempo)

    # set the playhead speed to reach the next beat LAG sec after the hand is expected to (at hand_time)
    def _aim(self, hand_time):
        self.rate = max(0.0, (self.hand_beat + 1 - self.beat)/max(hand_time + LAG - self.time, 1e-3))

    # the score's tempo (beats per minute) at this beat
    def midi_bpm(self, beat):
        return self.tempo_bpms[np.searchsorted(self.tempo_beats, max(beat, 0), side="right") - 1]

    def _send(self, chan, msg):
        if msg.type == "note_on":  # velocity 0 is a note off
            self.synth.noteon(chan, msg.note, msg.velocity)
        elif msg.type == "note_off":
            self.synth.noteoff(chan, msg.note)
        elif msg.type == "program_change":  # channel 9 of each port is percussion (bank 128)
            self.synth.program(chan, 128 if chan % 16 == 9 else 0, msg.program)
        elif msg.type == "control_change":
            self.synth.cc(chan, 11 if msg.control == 2 else msg.control, msg.value)  # MuseScore writes dynamics to CC2
        elif msg.type == "pitchwheel":
            self.synth.pitch_bend(chan, msg.pitch)

    # write the conducted tempo to a json file:
    #   beats: [quarter note, sec] when the music reached each conducted beat
    #   tempo: [quarter note, quarter notes per minute] over each conducted beat, until the next
    #   end: quarter note of the midi's last event
    # quarter notes count from the start of the midi file, in played order (repeats unrolled)
    def save(self, path):
        q = lambda beat: round(beat * self.unit, 6)
        beats = [[q(b), round(t, 4)] for b, t in self.log]
        tempo = [[q(b0), round(60*self.unit/(t1 - t0), 2)] for (b0, t0), (_, t1) in zip(self.log, self.log[1:])]
        with open(path, "w") as f:
            json.dump({"unit": self.unit, "end": q(self.events[-1][0]), "beats": beats, "tempo": tempo}, f)


# all channel events as a beat-sorted list of (beat, channel, msg).
# the file may use several MIDI ports, so channel = port * 16 + msg.channel
def load_events(mid, unit):
    events = []
    for track in mid.tracks:
        port = next((msg.port for msg in track if msg.type == "midi_port"), 0)  # musescore writes it after the setup
        tick = 0
        for msg in track:
            tick += msg.time
            if hasattr(msg, "channel"):
                events.append((tick/(mid.ticks_per_beat*unit), port*16 + msg.channel, msg))
    events.sort(key=lambda e: e[0])  # stable: keeps each track's order within a tick
    return events


# the file's tempo map: arrays of beats and beats per minute at each change. 120 quarters per minute until the first
def load_tempos(mid, unit):
    tempos = [(0.0, 120.0/unit)]
    for track in mid.tracks:
        tick = 0
        for msg in track:
            tick += msg.time
            if msg.type == "set_tempo":
                tempos.append((tick/(mid.ticks_per_beat*unit), mido.tempo2bpm(msg.tempo)/unit))
    tempos.sort(key=lambda t: t[0])  # stable: a change at beat 0 comes after the default, so it wins
    return np.array(tempos).T
