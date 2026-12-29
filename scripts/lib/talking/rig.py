"""Bend the two people of the background illustration without cutting them out.

The illustration is a single flat picture. Each person is moved by a smooth displacement that is
nothing at the edge of the table and grows towards the head, so there are no seams and nothing
hidden is ever uncovered. The confetti and the table stay where they are. All positions are pixels
of the 1280x720 illustration.
"""

import threading

import cv2
import numpy as np

SIZE = (1280, 720)
BOX = (420, 170, 440, 320)  # x, y, width, height of what is drawn
UP = 4                      # everything is bent at this many times the size
MIDDLE = 646                # the white between the two people
LINE = 3.8                  # width of the pen
INNER = 2.8                 # the same around the open mouths, where it is a little thinner
TALL = 200.0                # height above the table at which the body moves in full
CORAL = (255, 131, 104)

PEOPLE = [
    {"head": [(478, 200), (500, 185), (560, 185), (570, 215), (566, 262), (558, 280), (537, 291), (512, 285),
              (485, 268)],
     "pivot": (537, 300), "hand": [(505, 372), (530, 355), (560, 350), (563, 380), (548, 400), (510, 408)],
     "wrist": (508, 405),
     "upper": [(525.5, 268), (532, 266.7), (540, 264.4), (547.5, 261.7)],
     "lower": [(525.5, 268), (529.5, 271.6), (534, 273.4), (540, 272), (545.3, 268.5), (547.5, 261.7)],
     "smile": 3.4},
    {"head": [(717, 238), (728, 215), (760, 209), (792, 225), (796, 262), (789, 293), (775, 297), (745, 303),
              (722, 285)],
     "pivot": (752, 312), "hand": [(752, 352), (785, 342), (808, 365), (808, 392), (785, 400), (758, 385)],
     "wrist": (812, 392),
     "upper": [(735, 275.6), (739, 277.5), (744, 278.6), (750, 278.3), (754.7, 277.2)],
     "lower": [(735, 275.6), (738, 281), (741, 284.8), (743.8, 285.8), (748.3, 283.6), (754.7, 277.2)],
     "smile": 3.6},
]


def _curve(points, n=24):
    """A smooth line through the points, as n points evenly spread from first to last."""
    p = np.asarray(points, float)
    p = np.vstack([2 * p[0] - p[1], p, 2 * p[-1] - p[-2]])
    out = []
    for t in np.linspace(0, len(p) - 3 - 1e-9, n * 4):
        k, u = int(t), t % 1
        a, b, c, d = p[k:k + 4]
        out.append(0.5 * (2 * b + (c - a) * u + (2 * a - 5 * b + 4 * c - d) * u ** 2 + (3 * b - a - 3 * c + d) * u ** 3))
    out = np.array(out)
    way = np.r_[0, np.cumsum(np.hypot(*np.diff(out, axis=0).T))]
    return np.stack([np.interp(np.linspace(0, way[-1], n), way, out[:, i]) for i in (0, 1)], 1)


def _enlarge(image):
    """Enlarge so that shrinking gives back exactly what it was; at rest nothing may look different."""
    grow = lambda x: cv2.resize(x, None, fx=UP, fy=UP, interpolation=cv2.INTER_CUBIC)
    image = image.astype(np.float32)
    big = grow(image)
    for k in range(16):  # first smoothly; what is left is a trace, and goes evenly over each pixel
        left = image - _shrink(big)
        more = grow(left) if k < 6 else cv2.resize(left, None, fx=UP, fy=UP, interpolation=cv2.INTER_NEAREST)
        big = np.clip(big + more, 0, 255)
    return big


def _shrink(big):
    return cv2.resize(big, None, fx=1 / UP, fy=1 / UP, interpolation=cv2.INTER_AREA)


def _whole(image):
    return np.clip(np.round(image), 0, 255).astype(np.uint8)


class Rig:
    def __init__(self, path):
        picture = cv2.imread(str(path), cv2.IMREAD_COLOR)
        if picture is None or picture.shape[:2] != SIZE[::-1]:
            raise ValueError(f"{path} is not a {SIZE[0]}x{SIZE[1]} picture")
        self.picture = picture[..., ::-1].copy()
        x, y, w, h = BOX
        self.still = self.picture[y:y + h, x:x + w]
        confetti, self.erased = self._parts()
        people = self.still.copy()
        people[confetti] = 255
        self.people = _whole(_enlarge(people))
        people[self.erased[0] | self.erased[1]] = 255
        self.mouthless = _whole(_enlarge(people))
        alone = np.full_like(self.still, 255)
        alone[confetti] = self.still[confetti]
        self.confetti = alone
        self.canvas = threading.local()  # one for each thread, as copying it for every frame takes long

        self.gx, self.gy = np.meshgrid((np.arange(w * UP) + 0.5) / UP + x, (np.arange(h * UP) + 0.5) / UP + y)
        self.gx, self.gy = self.gx.astype(np.float32), self.gy.astype(np.float32)
        above = self._table()(self.gx) - self.gy
        self.body = (np.clip(above, 0, None) / TALL).astype(np.float32)
        self.heads = [self._weight(p["head"], 4, 26) * np.clip(above / 20, 0, 1) for p in PEOPLE]
        self.hands = [self._weight(p["hand"], 2, 16) * np.clip(above / 25, 0, 1) for p in PEOPLE]

    def _parts(self):
        """Mask of the confetti and one of each mouth, in the box."""
        ink = (self.still.min(2) < 255).astype(np.uint8)
        _, label, stats, centre = cv2.connectedComponentsWithStats(ink, connectivity=8)
        biggest = 1 + int(stats[1:, cv2.CC_STAT_AREA].argmax())
        confetti = np.zeros(ink.shape, bool)
        shift = np.array(BOX[:2])
        heads = [np.array(p["head"], np.float32) for p in PEOPLE]
        for k in range(1, len(stats)):
            inside = any(cv2.pointPolygonTest(head, tuple(map(float, centre[k] + shift)), False) >= 0 for head in heads)
            if k != biggest and not inside:
                confetti |= label == k
        mouths = []
        for p in PEOPLE:
            mouth = np.zeros(ink.shape, np.uint8)
            outline = np.vstack([p["upper"], p["lower"][::-1]]) - shift
            cv2.fillPoly(mouth, [np.round(outline).astype(np.int32)], 1)
            mouths.append(cv2.dilate(mouth, np.ones((3, 3), np.uint8), iterations=3) > 0)
        return confetti, mouths

    def _table(self):
        """Upper edge of the table as a function of x."""
        cream = (np.abs(self.still.astype(int) - (252, 255, 217)).max(2) < 6)
        xs, ys = [], []
        for x in range(self.still.shape[1]):
            rows = np.flatnonzero(cream[:, x])
            if len(rows) > 5:
                xs.append(x + BOX[0] + 0.5)
                ys.append(rows[0] + BOX[1] - LINE - 0.5)
        xs, ys = np.array(xs), np.array(ys)
        keep = np.ones(len(xs), bool)
        for _ in range(5):
            fit = np.polynomial.Polynomial.fit(xs[keep], ys[keep], 4)
            keep = np.abs(ys - fit(xs)) < 1.5
        return fit

    def _weight(self, outline, spare, fade):
        """1 within `spare` pixels of the outline, falling smoothly to 0 over the next `fade` pixels."""
        away = np.ones(self.gx.shape, np.uint8)
        points = (np.array(outline) - BOX[:2]) * UP
        cv2.fillPoly(away, [points.astype(np.int32)], 0)
        t = np.clip((cv2.distanceTransform(away, cv2.DIST_L2, 5) / UP - spare) / fade, 0, 1)
        return (1 - t * t * (3 - 2 * t)).astype(np.float32)

    def drawings(self, half=0.7):
        """{(left, right): picture} for every pair of mouths of lips.py. Only the mouths differ from the
        illustration, and the open ones are its own."""
        x, y, w, h = BOX
        out = {}
        for pair in np.ndindex(3, 3):
            art = self.still.copy()
            for person, erased, shape in zip(PEOPLE, self.erased, pair):
                if shape < 2:
                    art[erased] = 255
                    canvas = np.full((h * UP, w * UP, 3), 255, np.uint8)
                    self._mouth(canvas, person, (0.0, half)[shape], (LINE, INNER)[shape])
                    art = np.minimum(art, _shrink(canvas))
            out[pair] = self.picture.copy()
            out[pair][y:y + h, x:x + w] = art
        return out

    def _mouth(self, canvas, person, opening, width=None):
        """Draw a mouth: 0 is a closed smile, 1 the one of the illustration."""
        upper, lower = _curve(person["upper"]), _curve(person["lower"])
        t = np.linspace(0, 1, len(upper))[:, None]
        smile = upper[0] * (1 - t) + upper[-1] * t + np.c_[np.zeros(len(t)), 4 * t * (1 - t) * person["smile"]]
        # The lips part from the smile; opening wide draws the corners together a little.
        top = smile + min(opening, 1.0) * (upper - smile)
        low = smile + opening * (lower - smile)
        ring = np.vstack([top, low[::-1]])
        middle = (upper[0] + upper[-1]) / 2
        ring[:, 0] = middle[0] + (ring[:, 0] - middle[0]) * (1.03 - 0.06 * opening)
        points = np.round((ring - BOX[:2]) * UP * 16 - 8).astype(np.int32)
        cv2.fillPoly(canvas, [points], CORAL, cv2.LINE_AA, 4)
        # A thinner line while half open, or the inside of the mouth would not be seen at all.
        width = width or LINE - 1.4 * max(0.0, 4 * opening * (1 - opening))
        cv2.polylines(canvas, [points], True, (0, 0, 0), round(width * UP), cv2.LINE_AA, 4)

    def frame(self, poses, mouths=None):
        """The picture with each person in a pose {lean, lift, tilt, nod, wave}, in pixels and degrees; `mouths`
        are how wide they are open, or None to leave them as they are."""
        out = self.picture.copy()
        moving = [any(abs(v) > 1e-3 for v in pose.values()) for pose in poses]
        if mouths is None and not any(moving):
            return out
        source = self.people
        if mouths is not None:
            if not hasattr(self.canvas, "picture"):
                self.canvas.picture = self.mouthless.copy()
            source = self.canvas.picture
            for person, opening in zip(PEOPLE, mouths):
                (x0, y0), (x1, y1) = (np.min(person["upper"], 0) - 12 - BOX[:2]) * UP, (
                    np.max(person["lower"], 0) + 12 - BOX[:2]) * UP
                around = np.s_[int(y0):int(y1), int(x0):int(x1)]
                source[around] = self.mouthless[around]
                self._mouth(source, person, float(opening))
        dx, dy = np.zeros_like(self.gx), np.zeros_like(self.gy)
        split = (MIDDLE - BOX[0]) * UP
        for k, (person, pose) in enumerate(zip(PEOPLE, poses)):
            if not moving[k]:
                continue
            side = np.s_[:, :split] if k == 0 else np.s_[:, split:]
            gx, gy, body = self.gx[side], self.gy[side], self.body[side]
            head, hand = self.heads[k][side], self.hands[k][side]
            tilt, wave = np.radians(pose["tilt"]), np.radians(pose["wave"])
            (px, py), (wx, wy) = person["pivot"], person["wrist"]
            dx[side] = body * pose["lean"] - head * tilt * (gy - py) - hand * wave * (gy - wy)
            dy[side] = -body * pose["lift"] + head * (tilt * (gx - px) - pose["nod"]) + hand * wave * (gx - wx)
        x, y, w, h = BOX
        # What appears at a point comes from where the displacement started.
        bent = cv2.remap(source, (self.gx - dx - x) * UP - 0.5, (self.gy - dy - y) * UP - 0.5,
                         cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        both = np.minimum(_shrink(bent), self.confetti)
        middle = MIDDLE - x
        if mouths is None:  # enlarging and shrinking costs a trace of sharpness; whoever rests is left alone
            for moves, side in zip(moving, (np.s_[:, :middle], np.s_[:, middle:])):
                if not moves:
                    both[side] = self.still[side]
        out[y:y + h, x:x + w] = both
        return out
