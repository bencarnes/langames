"""Draws assets/bigfoot.png: a giant, shaggy sasquatch, seen from above.

It walks on its knuckles like a gorilla, and attacks by raising both fists and
pounding the ground. The frames are in the same order as in
make_monster_sheet.py, whose drawing helpers this uses, but they're bigger.

Run `python make_bigfoot_sheet.py` again after changing colors or shapes.
"""
import math
import os
import random

import pygame

from make_monster_sheet import (EYE, FRAMES, IRIS, MOUTH, OUTLINE, PIXEL_SIZE,
                                TOOTH, WALK_FRAMES, blob, dot, line)

ART = 128       # art pixels per frame side
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                   "assets", "bigfoot.png")

FUR = (86, 64, 48)
FUR_LT = (112, 86, 62)
FUR_HI = (138, 110, 80)
FUR_DK = (60, 45, 36)
HIDE = (104, 92, 84)        # bare skin: face, hands and feet
HIDE_LT = (134, 120, 108)
HIDE_DK = (72, 62, 58)
DUST = (148, 134, 112)
CRACK = (66, 58, 48)
BLOOD = (92, 40, 34)
BLOOD_DK = (70, 34, 30)


def shaggy(x, y, w, h, seed, tuft=3):
    """Points around an ellipse with a ragged, furry edge."""
    rng = random.Random(seed)
    count = max(12, int((w + h) / 3.2)) // 2 * 2
    points = []
    for i in range(count):
        a = 2 * math.pi * i / count
        grow = rng.uniform(0.4, 1) * tuft if i % 2 else 0
        # Tufts are swept back, away from the way it's walking
        points.append((x + math.cos(a) * (w / 2 + grow) - grow * 0.6,
                       y + math.sin(a) * (h / 2 + grow)))
    return points


def polygon(c, color, points, dx=0, dy=0):
    mid = c.get_width() // 2
    pygame.draw.polygon(c, color, [(round(mid + x + dx), round(mid + y + dy))
                                   for x, y in points])


def fur(c, x, y, w, h, seed, tuft=3):
    edge = shaggy(x, y, w, h, seed, tuft)
    for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        polygon(c, OUTLINE, edge, dx, dy)
    polygon(c, FUR_DK, edge)
    polygon(c, FUR, shaggy(x, y, w * 0.82, h * 0.82, seed + 1, tuft))
    polygon(c, FUR_LT, shaggy(x - w * 0.05, y - h * 0.06, w * 0.45, h * 0.5,
                              seed + 2, tuft))
    # Strands. The seed keeps them in place from frame to frame
    rng = random.Random(seed + 3)
    for _ in range(int(w * h / 38)):
        a, d = rng.uniform(0, 2 * math.pi), math.sqrt(rng.random()) * 0.42
        sx, sy = x + math.cos(a) * d * w, y + math.sin(a) * d * h
        color = rng.choice((FUR_DK, FUR_DK, FUR_LT, FUR_HI))
        line(c, (sx, sy), (sx - rng.randint(2, 4), sy + rng.randint(-1, 1)), color)


def draw_foot(c, x, y, side):
    """A very big foot, toes forward."""
    blob(c, x, y, 25, 14, HIDE_DK)
    blob(c, x - 1, y, 20, 10, HIDE, False)
    for i in range(5):
        toe = y - side * (5.5 - i * 2.8)
        size = 6 if i == 0 else 4
        blob(c, x + 13 - i * 0.8, toe, size, size, HIDE)
        dot(c, x + 13 - i * 0.8, toe - 1, HIDE_LT)


def draw_fist(c, x, y, size=16):
    blob(c, x, y, size, size, HIDE_DK)
    blob(c, x - 1, y - 1, size - 5, size - 5, HIDE, False)
    for i in range(4):      # knuckles along the front
        ky = y + (i - 1.5) * size * 0.24
        blob(c, x + size * 0.4, ky, 4, 4, HIDE_LT)


def draw_arm(c, side, shoulder, fist, seed, fist_size=16):
    """Shaggy arm from shoulder to fist, bowed outward at the elbow."""
    sx, sy = shoulder
    fx, fy = fist
    draw_fist(c, fx, side * fy, fist_size)
    ex, ey = (sx + fx) / 2, max(sy, fy) + 2
    fur(c, (ex + fx) / 2 - 1, side * (ey + fy) / 2, 21, 15, seed + 10)
    fur(c, (sx + ex) / 2, side * (sy + ey) / 2, 25, 19, seed)


def draw_head(c, x, y=0, mood="angry", jaw=0):
    # Lower jaw, sticking out in front
    blob(c, x + 9 + jaw / 2, y, 13 + jaw, 15, MOUTH if jaw else HIDE_DK)
    if jaw:
        for side in (-1, 1):
            line(c, (x + 13 + jaw, y + side * 4), (x + 10 + jaw, y + side * 4),
                 TOOTH, 2)
            dot(c, x + 14 + jaw, y + side * 1, TOOTH)
    fur(c, x, y, 27, 25, 500, 2)
    blob(c, x + 8, y, 11, 19, HIDE)                         # face
    blob(c, x + 11, y, 6, 9, HIDE_LT, False)                # muzzle
    for side in (-1, 1):
        dot(c, x + 13, y + side * 2, OUTLINE)               # nostrils
        ex, ey = x + 8, y + side * 6
        if mood == "angry":
            blob(c, ex, ey, 5, 5, EYE)
            blob(c, ex + 1, ey, 3, 3, IRIS, False)
            dot(c, ex + 1, ey, OUTLINE)
        elif mood == "hurt":
            line(c, (ex - 2, ey - 1), (ex + 2, ey), OUTLINE, 2)
        else:
            blob(c, ex, ey, 5, 5, EYE)
            line(c, (ex - 2, ey - 2), (ex + 1, ey + 1), OUTLINE)
            line(c, (ex + 1, ey - 2), (ex - 2, ey + 1), OUTLINE)
        # Heavy brow
        line(c, (x + 3, y + side * 9), (x + 6, y + side * 2), FUR_DK, 3)
    line(c, (x - 10, y), (x + 3, y), FUR_HI, 2)             # crest


def draw_torso(c, x=0, sway=0, length=44, width=62):
    fur(c, x - 17, -sway, 34, 40, 100)              # rump
    fur(c, x, sway, length, width, 200, 4)          # shoulders and back
    line(c, (x - 26, -sway), (x + 8, sway), FUR_DK, 2)
    # Silver saddle, like an old male gorilla's
    for i in range(-3, 4):
        line(c, (x - 12 - abs(i), i * 4), (x - 18 - abs(i), i * 4), FUR_HI)


def draw_walk(c, i):
    phase = 2 * math.pi * i / WALK_FRAMES
    swing = math.sin(phase)
    sway = 1.5 * math.cos(phase)
    # Each arm swings with the opposite leg, and the knuckles take the weight
    for side in (-1, 1):
        draw_foot(c, -22 - side * 9 * swing, side * 17, side)
    for side in (-1, 1):
        reach = side * swing
        lifted = max(0, side * math.cos(phase))
        draw_arm(c, side, (4, 28 + side * sway), (25 + 10 * reach, 31 - 2 * lifted),
                 300 + side, 16 + round(2 * lifted))
    draw_torso(c, 0, sway)
    draw_head(c, 23, sway)


def draw_hurt(c):
    for side in (-1, 1):
        draw_foot(c, -22 - side * 5, side * 18, side)
        draw_arm(c, side, (0, 29), (17, 34), 300 + side)
    draw_torso(c, -3, 1)
    draw_head(c, 18, 3, "hurt", 5)


def draw_windup(c):
    for side in (-1, 1):
        draw_foot(c, -14, side * 18, side)
    draw_torso(c, -8, 0, 38, 62)
    draw_head(c, 10, 0, "angry", 7)
    # Fists raised overhead: nearest the viewer, so biggest and on top
    for side in (-1, 1):
        fur(c, -8, side * 30, 26, 20, 300 + side)
        fur(c, 2, side * 27, 22, 17, 310 + side)
        draw_fist(c, 13, side * 23, 22)


def draw_pound(c):
    # Cracks and dust where the fists come down
    rng = random.Random(7)
    for i in range(12):
        a = 2 * math.pi * i / 12 + rng.uniform(-0.2, 0.2)
        near, far = rng.uniform(8, 11), rng.uniform(16, 20)
        line(c, (43 + math.cos(a) * near * 0.8, math.sin(a) * near * 1.6),
             (43 + math.cos(a) * far * 0.8, math.sin(a) * far * 1.6), CRACK, 2)
    for i in range(16):
        a = 2 * math.pi * i / 16 + 0.2
        size = rng.randint(3, 7)
        blob(c, 43 + math.cos(a) * 15, math.sin(a) * 26, size, size, DUST, False)
    for side in (-1, 1):
        draw_foot(c, -28, side * 16, side)
        draw_fist(c, 44, side * 9, 19)
        fur(c, 31, side * 15, 25, 17, 310 + side)
        fur(c, 15, side * 24, 28, 20, 300 + side)
    draw_torso(c, 0, 0, 46, 58)
    draw_head(c, 21, 0, "angry", 5)


def draw_blood(c, spots):
    for color, less in ((BLOOD_DK, 0), (BLOOD, 6)):
        for x, y, w, h in spots:
            blob(c, x, y, max(2, w - less), max(2, h - less), color, False)


def draw_dying(c, stage):
    draw_blood(c, [(10, 0, 50 + 14 * stage, 60 + 14 * stage)])
    for side in (-1, 1):
        draw_foot(c, -26 - 3 * stage, side * (18 + 2 * stage), side)
        draw_arm(c, side, (3, 29), (20 + 8 * stage, 37 + 3 * stage), 300 + side)
    draw_torso(c, 0, 2, 44 + 2 * stage, 60)
    draw_head(c, 23 + 2 * stage, 3 + 3 * stage, "dead", 3)


def draw_remains(c):
    draw_blood(c, [(4, 2, 78, 76), (30, -26, 32, 26), (34, 28, 28, 24),
                   (-30, 28, 26, 20), (50, 4, 16, 20), (-44, -20, 9, 7),
                   (52, -34, 7, 6), (10, 47, 10, 7)])
    # Flat on its face, limbs sprawled
    draw_foot(c, -38, -21, -1)
    draw_foot(c, -35, 24, 1)
    fur(c, -24, -17, 24, 17, 400)
    fur(c, -22, 19, 24, 17, 410)
    draw_arm(c, -1, (6, 28), (33, 38), 299)
    draw_arm(c, 1, (0, 29), (-9, 45), 301)
    draw_torso(c, 0, 1, 46, 58)
    for x, y in ((-8, -12), (4, 9), (-14, 8), (8, -17)):    # wounds
        blob(c, x, y, 7, 5, BLOOD_DK, False)
        blob(c, x, y, 4, 3, BLOOD, False)
    draw_head(c, 26, 7, "dead", 4)


def draw_frame(i):
    c = pygame.Surface((ART, ART), pygame.SRCALPHA)
    if i < WALK_FRAMES:
        draw_walk(c, i)
    else:
        [draw_hurt,
         lambda c: draw_dying(c, 0),
         lambda c: draw_dying(c, 1),
         draw_remains,
         draw_windup,
         draw_pound][i - WALK_FRAMES](c)
    return pygame.transform.scale_by(c, PIXEL_SIZE)


def main():
    size = ART * PIXEL_SIZE
    sheet = pygame.Surface((size * FRAMES, size), pygame.SRCALPHA)
    for i in range(FRAMES):
        sheet.blit(draw_frame(i), (i * size, 0))
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    pygame.image.save(sheet, OUT)
    print(f"Wrote {OUT} ({sheet.get_width()}x{sheet.get_height()})")


if __name__ == "__main__":
    main()
