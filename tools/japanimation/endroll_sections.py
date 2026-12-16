"""Edit-friendly sections in full-body reference pixels, y down, depth toward camera."""

import argparse
from pathlib import Path

import cv2
import numpy as np

from astrally.direct.backends import save
from astrally.movie.project import read_json, sha256

# Crown-to-sole units. Shoulder, elbow, wrist, hips, knee, ankle, cuff, face and eye lines.
LANDMARKS = {
    "akari": ([50, 164], [63, 245], [92, 310], 310, 439, 560, 198, 118, 80),
    "nagi": ([50, 143], [64, 230], [86, 315], 302, 441, 560, 208, 101, 65),
    "ritsu": ([49, 134], [63, 211], [88, 292], 283, 428, 575, 173, 90, 52),
}


def extent(row):
    x = np.flatnonzero(row)
    return (int(x[0]) - 180, int(x[-1]) - 179) if len(x) else (-1, 1)


def build(folder):
    rec = read_json(folder / "views.json")
    actor = rec["character"]
    images = {}
    for view, entry in rec["registration"].items():
        path = folder / (view + ".png")
        if sha256(path) != entry["sha256"]:
            raise ValueError("Changed registered drawing")
        images[view] = cv2.imread(str(path), -1)
    front = images["front"][60:680, :, 3]
    side = images["right"][60:680, :, 3]
    back = images["back"][60:680, :, 3]
    shoulder, elbow, wrist, hip, knee, ankle, cuff, chin, eye = LANDMARKS[actor]
    ak = actor == "akari"
    ng = actor == "nagi"
    shoulder_y = shoulder[1]
    sx = shoulder[0]
    waist = 240 if ak else (260 if ng else 210)
    hem = 515 if ak else (540 if ng else 574)
    root_y = hip + 32
    bones = {}
    pieces = []

    def bone(name, parent, a, b):
        bones[name] = dict(parent=parent, head=a, tail=b)

    def part(name, rows, binding, color, lining=False):
        pieces.append(dict(name=name, sections=rows, weights=binding, color=color, lining=lining))

    def radius(y):
        x0, x1 = extent(front[y])
        b0, b1 = extent(back[y])
        return (x1 - x0 + b1 - b0) / 4

    skin = "f3c5a5"
    hair = "833e24" if ak else ("302c32" if ng else "552e44")
    top = "df9b35" if ak else ("7c98b8" if ng else "996d8a")
    pants = "3e526f" if ak else ("2a2939" if ng else "342e37")
    bone("root", None, [0, 0, hip], [0, 0, waist])
    bone("spine", "root", [0, 0, waist], [0, 0, shoulder_y])
    bone("neck", "spine", [0, 0, shoulder_y], [0, 0, chin - 4])
    bone("head", "neck", [0, 0, chin - 4], [0, 0, 8])
    hair_end = 146 if ak else (105 if ng else 259)
    bone("hair.root", "head", [0, -28, 29], [0, -49, 75])
    bone("hair.tip", "hair.root", [0, -49, 75], [0, -48, hair_end])
    part(
        "neck",
        [[chin - 19, 0, 0, 18, 16], [chin + 8, 0, 0, 14, 14], [shoulder_y, 0, 0, 24, 19]],
        ["neck"],
        skin,
    )
    head = []
    for y in range(5, chin + 1, 3):
        f = y / chin
        r = np.interp(f, [0, 0.14, 0.35, 0.62, 0.8, 0.94, 1], [7, 31, 40, 38, 32, 16, 5])
        lo, hi = extent(side[y])
        lo = max(lo, -52)
        hi = max(hi, 11)
        head.append([y, 0, (hi + lo) / 2, r, (hi - lo) / 2])
    part("head", head, ["head"], skin)
    cap = []
    for y in range(3, hair_end, 4):
        a, b = extent(side[y])
        wide = radius(y)
        if y > chin * 0.45:
            b = min(b, -15)
        if ak:
            wide = np.interp(y, [3, 18, 50, 80, 118, 146], [9, 31, 50, 44, 32, 5])
            a = max(a, -54)
            if y > 114:
                break
            b = min(b, -40) if y > chin * 0.55 else b
        elif ng:
            wide = min(wide, 49)
        else:
            wide = min(wide, 55)
            if y > 95:
                b = min(b, -32)
                wide *= np.interp(y, [100, 200, 260], [1, 1, 0.42])
        cap.append([y, 0, (a + b) / 2, max(4, wide), max(4, (b - a) / 2)])
    part("hair", cap, ["head", "hair.root", "hair.tip"], hair)
    if ak:
        for i, dx in enumerate((-20, 0, 20)):
            rows = []
            for y in range(7, 145 - i * 6, 4):
                t = (y - 7) / (139 - i * 6)
                w = np.interp(t, [0, 0.21, 0.55, 0.89, 1], [4, 20, 23, 13, 2])
                d = np.interp(t, [0, 0.24, 0.68, 1], [-38, -69, -78, -56])
                rows.append([y, dx * (0.45 + t) - 11 * t, d, w, 1.15 * w])
            part("tail" + str(i), rows, ["hair.root", "hair.tip"], hair)
    torso = []
    for y in range(chin + 7, root_y, 4):
        r = np.interp(
            y,
            [chin + 7, shoulder_y - 15, shoulder_y + 24, waist, hip, root_y],
            [14, 47, 48, 42 if ak else (59 if ng else 41), 60, 61 if ak else (65 if ng else 56)],
        )
        a, b = extent(side[y])
        if actor == "ritsu":
            a = max(a, -37)
        if ak and y < 172:
            a = max(a, -35)
            b = max(b, 7)
        if ak and y < 146:
            r = min(21, r)
        torso.append([y, 0, (a + b) / 2, r, max(12, (b - a) / 2)])
    part("torso", torso, ["root", "spine"], top)
    for sign, suffix in [(-1, ".R"), (1, ".L")]:

        def p(x, y, d=0, sign=sign):
            return [sign * x, d, y]

        def limb(label, parent, a, b, suffix=suffix):
            bone(label + suffix, parent, a, b)

        shoulder_pt = p(*shoulder)
        elbow_pt = p(*elbow)
        wrist_pt = p(*wrist)
        hand_pt = p(wrist[0] + 8, wrist[1] + 27)
        limb("upper", "spine", shoulder_pt, elbow_pt)
        limb("forearm", "upper" + suffix, elbow_pt, wrist_pt)
        limb("palm", "forearm" + suffix, wrist_pt, hand_pt)
        arm = []
        sleeve = []
        for y in range(shoulder_y - 16, wrist[1] + 4, 3):
            x = np.interp(y, [shoulder_y, elbow[1], wrist[1]], [sx, elbow[0], wrist[0]])
            width = np.interp(
                y,
                [shoulder_y - 16, shoulder_y + 12, elbow[1], elbow[1] + 15, wrist[1]],
                [6, 13, 10, 12, 7],
            )
            arm.append([y, sign * x, 0, width, width * 1.12])
            if y <= cuff:
                t = (y - shoulder_y + 16) / (cuff - shoulder_y + 16)
                half = np.interp(t, [0, 0.27, 1], [6, 17, 19 if ak else 25])
                sleeve.append([y, sign * (x - 4 * (1 - t)), 0, half, half * 1.25])
        part("sleeve" + suffix, sleeve, ["spine", "upper" + suffix], top, True)
        part("arm" + suffix, arm, ["upper" + suffix, "forearm" + suffix, "palm" + suffix], skin)
        part(
            "palm" + suffix,
            [
                [wrist[1] + dy, sign * (wrist[0] + dx), 0, r, r * 0.73]
                for dy, dx, r in [(-4, 0, 6), (8, 3, 8), (23, 8, 10), (28, 9, 8)]
            ],
            ["palm" + suffix],
            skin,
        )
        for f, length in enumerate([14, 18, 21, 19, 15]):
            x = wrist[0] + (f - 1) * 4 + 2
            y = wrist[1] + (12 if f == 0 else 24)
            dx = [-5, 0, 1, 2, 3][f]
            name = ["thumb", "index", "middle", "ring", "little"][f]
            limb(name, "palm" + suffix, p(x, y), p(x + dx, y + length))
            part(
                name + suffix,
                [
                    [y + length * t, sign * (x + dx * t), 0, r, r]
                    for t, r in [(0, 2.2), (0.6, 1.95), (0.94, 1.6), (1, 0.9)]
                ],
                [name + suffix],
                skin,
            )
        thigh = p(30, hip)
        kneep = p(32, knee, -6)
        foot = p(32, ankle, -19)
        limb("thigh", "root", thigh, kneep)
        limb("shin", "thigh" + suffix, kneep, foot)
        limb("foot", "shin" + suffix, foot, p(32, 607, 34))
        leg = []
        for y in range(hip - 4, ankle + 18, 3):
            a, b = extent(side[y])
            # Silhouettes on a hip scan line may include both hands.
            central = np.flatnonzero(front[y, 110:250]) - 70
            r = (
                min(64 if ak else (68 if ng else 57), max(abs(central.min()), abs(central.max())))
                if y < 378
                else radius(y)
            )
            gap = np.interp(
                y, [root_y, knee, hem, hem + 6], [0, 9 if ak else 3, 8 if ak else 4, 20]
            )
            half = max(5, (r - gap) / 2)
            if y > hem:
                half = 11
            leg.append(
                [y, sign * (32 if y > hem else half + gap), (a + b) / 2, half, max(9, (b - a) / 2)]
            )
        part("leg" + suffix, leg, ["thigh" + suffix, "shin" + suffix, "foot" + suffix], pants)
        part(
            "shoe" + suffix,
            [
                [y, sign * 33, (a + b) / 2, r, (b - a) / 2]
                for y, a, b, r in [
                    (ankle - 1, -32, -7, 9),
                    (ankle + 16, -40, 0, 15),
                    (600, -47, 30, 19),
                    (612, -48, 42, 20),
                    (619, -47, 40, 20),
                ]
            ],
            ["foot" + suffix],
            "e7dbcb" if actor != "ritsu" else "302731",
        )
    return dict(
        character=actor,
        reference_height=620,
        normalised_height_m=1.65,
        views_sha256=sha256(folder / "views.json"),
        eye_y=eye,
        chin_y=chin,
        parts=pieces,
        bones=bones,
        review="pending",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    for actor in LANDMARKS:
        folder = args.root / actor
        save(folder / "sections.json", build(folder))
