"""Turn a conducted tempo (a json from conduct.py) into a few tempo markings, added to the json as
    "markers": [[quarter note, quarter notes per minute], ...], and "range": [first, last quarter note] they cover

    python smooth.py song.tempo.json [--min-interval 4] [--keyframe-threshold 5] [--interpolate-num 3]
                                     [--start 0] [--end 64]

start / end: only use the conducted beats from start to end (beat numbers from 0, as in conduct.py)

1. a running median over MEDIAN_BEATS beats removes the hand's jitter and holds, but keeps real changes sharp
2. keyframes: the fewest beats such that straight lines between them stay within keyframe_threshold % of that
   tempo (Ramer-Douglas-Peucker). an abrupt change gives two keyframes close together, a ramp one at each end
3. between keyframes whose tempos differ by more than keyframe_threshold %, interpolate_num more, evenly
4. markers closer than min_interval quarter notes: the later one wins (it starts the new tempo); the first stays
5. each marker's tempo makes its stretch last as long as the smoothed performance did, so playback reaches every
   marker when the conductor did (minus jitter and holds). a marker within keyframe_threshold/2 % of the one
   before is dropped, and that one's stretch recomputed
"""
import argparse
import json

import numpy as np

MEDIAN_BEATS = 5  # odd


def markers(beats, unit, min_interval=4.0, keyframe_threshold=5.0, interpolate_num=3, start=0, end=None):
    k, t = select(beats, unit, start, end)  # beat numbers, and when the music reached them
    if len(t) < 2:
        return []
    pad = MEDIAN_BEATS//2
    bpm = np.median(np.lib.stride_tricks.sliding_window_view(np.pad(60/np.diff(t), pad, mode="edge"), MEDIAN_BEATS),
                    axis=1)  # smoothed tempo over each beat, in conducted beats per minute
    tol = keyframe_threshold/100

    keys = keyframes(bpm, tol)
    spots = []  # beat numbers
    for a, b in zip(keys, keys[1:]):
        spots.append(a)
        if abs(bpm[b]/bpm[a] - 1) > tol:  # a ramp: as many as fit min_interval apart
            n = min(interpolate_num, int((b - a)*unit/min_interval) - 1)
            spots += [round(s) for s in np.linspace(a, b, n + 2)[1:-1]]
    spots.append(keys[-1])

    kept = [spots[0]]
    for s in spots[1:]:
        if (s - kept[-1])*unit >= min_interval:
            kept.append(s)
        elif len(kept) > 1:
            kept[-1] = s

    begin = np.concatenate([[0], np.cumsum(60/bpm)])  # smoothed time at the start of each beat, and the end
    while True:
        ends = kept[1:] + [len(bpm)]
        tempos = [60*(k1 - k0)*unit/(begin[k1] - begin[k0]) for k0, k1 in zip(kept, ends)]  # quarters per minute
        # a marker within half the threshold of the one before is noise: merge its stretch into that one's
        same = [i for i in range(1, len(kept)) if abs(tempos[i]/tempos[i - 1] - 1) < tol/2]
        if not same:
            return [[float((k[0] + i)*unit), round(tempo)] for i, tempo in zip(kept, tempos)]
        del kept[same[0]]


# the conducted beats (beat number, sec) from start to end
def select(beats, unit, start=0, end=None):
    k = np.array([round(q/unit) for q, _ in beats])
    keep = (k >= start) & (k <= (end if end is not None else np.inf))
    return k[keep], np.array([sec for _, sec in beats])[keep]


# indices of the fewest points such that straight lines between them stay within tol (a fraction) of y
def keyframes(y, tol):
    keep, stack = {0, len(y) - 1}, [(0, len(y) - 1)]
    while stack:
        a, b = stack.pop()
        if b - a < 2:
            continue
        err = np.abs(y[a+1:b]/np.linspace(y[a], y[b], b - a + 1)[1:-1] - 1)
        i = a + 1 + int(np.argmax(err))
        if err[i - a - 1] > tol:
            keep.add(i)
            stack += [(a, i), (i, b)]
    return sorted(keep)


# add markers to a json from conduct.py
def smooth_file(path, **params):
    with open(path) as f:
        data = json.load(f)
    data["markers"] = markers(data["beats"], data["unit"], **params)
    k, _ = select(data["beats"], data["unit"], params.get("start", 0), params.get("end"))
    data["range"] = [float(k[0]*data["unit"]), float(k[-1]*data["unit"])] if len(k) else []
    data["smoothing"] = params
    with open(path, "w") as f:
        json.dump(data, f)
    return data["markers"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="add tempo markings to a json from conduct.py")
    parser.add_argument("json")
    parser.add_argument("--min-interval", type=float, default=4.0, help="quarter notes between markers, at least")
    parser.add_argument("--keyframe-threshold", type=float, default=5.0, help="percent: smaller finds more changes")
    parser.add_argument("--interpolate-num", type=int, default=3, help="markers between keyframes of a ramp, at most")
    parser.add_argument("--start", type=int, default=0, help="first conducted beat to use (from 0)")
    parser.add_argument("--end", type=int, help="last conducted beat to use (default: the last)")
    a = parser.parse_args()
    for quarter, tempo in smooth_file(a.json, min_interval=a.min_interval, keyframe_threshold=a.keyframe_threshold,
                                      interpolate_num=a.interpolate_num, start=a.start, end=a.end):
        print(f"quarter {quarter:8.2f}: {tempo} quarters/min")
