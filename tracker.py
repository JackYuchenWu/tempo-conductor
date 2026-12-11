"""The hand: its velocity from the cursor (Tracker), and a fading trail behind it (Wand).
From concert-master's controls.py."""
from collections import deque

from kivy.graphics import InstructionGroup, Color, Line


class Tracker:
    """Velocity (px/sec) of the cursor, from its two latest samples."""

    def __init__(self):
        self.last = None  # (t, x, y)
        self.v = (0.0, 0.0)

    def update(self, x, y, t):
        if self.last is not None:
            t0, x0, y0 = self.last
            if t - t0 < 1e-4:
                return
            self.v = ((x - x0)/(t - t0), (y - y0)/(t - t0))
        self.last = (t, x, y)

    # velocity at time t: none if the cursor hasn't moved for 50 ms
    def speed(self, t):
        return self.v if self.last is not None and t - self.last[0] <= 0.05 else (0.0, 0.0)


class Wand(InstructionGroup):
    """A trail of the cursor's recent positions, fading over lifetime sec."""

    def __init__(self, lifetime=0.2, max_points=20):
        super().__init__()
        self.lifetime = lifetime
        self.points = deque(maxlen=max_points)  # (t, x, y)
        self.segments = []
        for _ in range(max_points - 1):
            color, line = Color(1, 1, 1, 0), Line(width=3)
            self.add(color)
            self.add(line)
            self.segments.append((color, line))

    def add_point(self, x, y, t):
        self.points.append((t, x, y))

    def on_update(self, t):
        while self.points and t - self.points[0][0] > self.lifetime:
            self.points.popleft()
        p = self.points
        for i, (color, line) in enumerate(self.segments):
            if i < len(p) - 1:
                (t0, x0, y0), (_, x1, y1) = p[i], p[i+1]
                color.a = max(0.0, 1 - ((t - t0)/self.lifetime)**1.5)
                line.points = [x0, y0, x1, y1]
            else:
                color.a = 0
