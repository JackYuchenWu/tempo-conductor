# tempo-conductor

Conduct a MIDI file with the trackpad: the music follows your beats. When it ends (or you press Esc), the tempo
you conducted is saved to a JSON file, for a MuseScore plugin to turn into tempo markings.

    python conduct.py song.mid                # saves song.tempo.json
    python conduct.py song.mid -o out.json --unit 1.5
    python conduct.py song.mid --start 16 --end 64   # only conduct beats 16 to 64

Each beat is the bottom of a bounce: move down, then up. Your first beat is the preparatory beat; the music starts
on your second. If you stop, the music waits at the next beat.

Space turns auto mode on and off: the music plays on by itself at the tempo you conducted, following the score's
tempo changes (raise `AUTO_BLEND` in conductor.py to make it drift to the score's tempo). When you turn it off,
your next beat continues from the music.

`--unit` is quarter notes per conducted beat: 1 for x/4 (default), 1.5 for 6/8 conducted in 2, 2 for cut time.

## Output

```json
{"unit": 1.0,
 "beats": [[0.0, 3.49], [1.0, 3.93], ...],
 "tempo": [[0.0, 135.96], [1.0, 113.52], ...]}
```

- `beats`: `[quarter note, sec]`, when the music reached each conducted beat.
- `tempo`: `[quarter note, quarter notes per minute]` over each conducted beat, until the next.

Quarter notes count from the start of the MIDI file in played order: a MIDI exported from MuseScore plays repeats
out, so a repeated passage appears twice.

## Tempo markers

When it saves, conduct.py also adds `"markers": [[quarter note, quarter notes per minute], ...]`: a few tempo
markings that reproduce the conducted tempo, without the hand's jitter. To try other settings on the same take:

    python smooth.py song.tempo.json --min-interval 4 --keyframe-threshold 5 --interpolate-num 3

- `--min-interval`: quarter notes between markers, at least.
- `--keyframe-threshold`: percent. A tempo change smaller than this is ignored; smaller finds more changes.
- `--interpolate-num`: markers added inside a gradual change (accelerando, ritardando), at most.

## MuseScore 3 plugin

`musescore/ConductTempo.qml` (MuseScore 3.5 or later) runs all of this from MuseScore.

1. Install (Windows): double-click `install.bat` and give it your MuseScore 3 folder. It sets up its own python
   and packages in this folder (nothing else on your computer changes; delete the folder to uninstall), copies the
   plugin into MuseScore's `plugins` folder, enables it, and turns off Edit > Preferences > Export > MIDI >
   Expand repeats, so the MIDI's beats line up with the score's. Close MuseScore first, or it tells you how to do
   those two settings by hand. Don't move this folder afterwards (or run `install.bat` again if you do).
2. Plugins > Conduct Tempo. "Python" and "tempo-conductor folder" are already filled in by the installer.
3. **Conduct**: exports the score as MIDI and opens the conducting window, from the start beat to the end beat.
   It closes itself at the end beat (Esc stops early); the dialog notices when the tempo is saved.
4. **Insert markers**: smooths the take with the dialog's settings and inserts tempo markings between the start
   and end beats (conducted beats, from 0). Plain metronome markings ("♩ = 120") there are replaced; worded ones
   ("Allegro") stay, but play the conducted tempo. After the end beat it restores the score's tempo. Ctrl+Z
   undoes it all. The inserted markings are invisible unless "Show inserted markings" is checked: they still set
   the tempo, and View > Show Invisible shows them in grey.

Insert again with other settings without conducting again: each insert replaces the last one's markings.

## Files

- `conduct.py`: the window, the mouse, and saving.
- `smooth.py`: turns the conducted tempo into tempo markers.
- `musescore/ConductTempo.qml`: the MuseScore 3 plugin.
- `conductor.py`: plays the MIDI at the conducted tempo (beat detection and tempo following) and logs the beats.
- `sound.py`: audio output (SDL, as shipped with kivy) and the synth (FluidSynth). It uses MuseScore's soundfont
  when `config.json` names it, else downloads MuseScore General to `~/.tempo-conductor` the first time (~200 MB).
- `install.bat` / `install.ps1`: the Windows installer; it writes `config.json` (FluidSynth's folder, the soundfont).
- `tracker.py`: the hand's velocity from the cursor, and its trail.

## Requirements

`install.bat` handles these. By hand: Windows, Python 3.10+, `pip install kivy mido numpy pyfluidsynth`, and the
FluidSynth library (`conda install -c conda-forge fluidsynth`, or a `config.json` with `"fluidsynth"` set to the
folder holding its DLL).
