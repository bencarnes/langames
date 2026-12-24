"""Draws assets/crab.png: a crab-like alien with two eye stalks and a big
toothy mouth, seen from above.

The frames are in the same order as in make_monster_sheet.py, whose drawing
helpers this uses, so the game can animate both monsters the same way.

Run `python make_crab_sheet.py` again after changing colors or shapes.
"""
import math
import os

import pygame

from make_monster_sheet import (ART, EYE, EYE_SHADE, FRAMES, MOUTH, OUTLINE,
                                PIXEL_SIZE, TOOTH, WALK_FRAMES, blob, dot, line)

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                   "assets", "crab.png")

SHELL = (120, 72, 58)
SHELL_LT = (146, 96, 74)
SHELL_HI = (172, 128, 100)
SHELL_DK = (84, 50, 44)
LEG = (100, 62, 50)
GULLET = (48, 20, 22)
BLOOD = (74, 92, 98)        # crabs bleed blue
BLOOD_DK = (54, 68, 76)
BLOOD_LT = (108, 128, 130)


def limb(c, points, color, width=2):
    for a, b in zip(points, points[1:]):
        line(c, a, b, OUTLINE, width + 2)
    for a, b in zip(points, points[1:]):
        line(c, a, b, color, width)


def draw_leg(c, side, hip_x, foot_x, reach=18):
    limb(c, [(hip_x, side * 9), ((hip_x + foot_x) / 2 - 1, side * (reach - 3)),
             (foot_x, side * reach)], LEG)
    dot(c, foot_x, side * reach, SHELL_DK)


def draw_claw(c, side, x, y, gape):
    """A pincer whose jaws point forward; gape is how far they're open."""
    limb(c, [(3, side * 9), (x - 5, side * (y + 1))], LEG, 3)
    for jaw in (-1, 1):
        tip = (x + 7, side * y + jaw * (1 + gape))
        line(c, (x + 1, side * y + jaw * 2), tip, OUTLINE, 5)
    blob(c, x, side * y, 9, 8, SHELL)
    for jaw in (-1, 1):
        tip = (x + 6, side * y + jaw * (1 + gape))
        line(c, (x + 1, side * y + jaw * 2), tip, SHELL_LT, 2)
        dot(c, *tip, TOOTH)
    blob(c, x - 1, side * y - 1, 4, 3, SHELL_HI, False)


def draw_shell(c, x=-3, w=18, h=25):
    blob(c, x, 0, w, h, SHELL_DK)
    blob(c, x, 0, w - 3, h - 3, SHELL, False)
    blob(c, x - 2, -2, w * 0.6, h * 0.6, SHELL_LT, False)
    blob(c, x - 3, -4, w * 0.25, h * 0.2, SHELL_HI, False)
    # Ridges and bumps along the back
    for bx, by in ((-6, 0), (-5, 5), (-5, -8), (-2, 9), (0, 5), (-2, 2)):
        dot(c, x + bx, by, SHELL_DK)
        dot(c, x + bx + 1, by, SHELL_DK)


def draw_mouth(c, x, w, h):
    blob(c, x, 0, w, h, MOUTH)
    blob(c, x + 1, 0, w - 4, h - 4, GULLET, False)
    # Teeth all the way around, pointing in
    for i in range(12):
        a = 2 * math.pi * i / 12
        for r in (0.42, 0.3):
            dot(c, x + math.cos(a) * w * r, math.sin(a) * h * r, TOOTH)


def draw_eye(c, side, base, tip, mood="angry"):
    limb(c, [(base[0], side * base[1]), (tip[0], side * tip[1])], SHELL_HI, 3)
    x, y = tip[0], side * tip[1]
    blob(c, x, y, 7, 7, EYE_SHADE)
    blob(c, x, y, 5, 5, EYE, False)
    if mood == "angry":
        blob(c, x + 1, y, 3, 3, OUTLINE, False)
        line(c, (x - 3, y), (x - 1, y + side * 3), SHELL_DK, 2)   # lid
    else:
        color = MOUTH if mood == "hurt" else OUTLINE
        line(c, (x - 2, y - 2), (x + 1, y + 1), color)
        line(c, (x + 1, y - 2), (x - 2, y + 1), color)


def draw_walk(c, i):
    phase = 2 * math.pi * i / WALK_FRAMES
    for side in (-1, 1):
        for n, (hip_x, foot_x) in enumerate(((2, 5), (-3, -3), (-8, -11))):
            p = phase + math.pi * ((n + (side > 0)) % 2)
            draw_leg(c, side, hip_x, foot_x + 2.5 * math.sin(p),
                     18 - 2 * max(0, math.cos(p)))
    for side in (-1, 1):
        draw_claw(c, side, 11 + side * math.sin(phase), 12,
                  1.5 + math.sin(phase * 2) * 0.8)
    draw_mouth(c, 8, 13, 17)
    draw_shell(c, -4, 16, 25)
    for side in (-1, 1):
        draw_eye(c, side, (-6, 3), (4, 8 + 0.8 * math.sin(phase + side)))


def draw_hurt(c):
    for side in (-1, 1):
        for hip_x, foot_x in ((2, 8), (-3, -3), (-8, -14)):
            draw_leg(c, side, hip_x, foot_x, 19)
        draw_claw(c, side, 7, 15, 3)
    draw_mouth(c, 7, 12, 16)
    draw_shell(c, -4, 17, 26)
    for side in (-1, 1):
        draw_eye(c, side, (-7, 3), (-1, 11), "hurt")


def draw_windup(c):
    for side in (-1, 1):
        for hip_x, foot_x in ((2, 6), (-3, -1), (-8, -9)):
            draw_leg(c, side, hip_x, foot_x)
        draw_claw(c, side, 6, 15, 4)
    draw_mouth(c, 6, 14, 18)
    draw_shell(c, -5, 16, 26)
    for side in (-1, 1):
        draw_eye(c, side, (-8, 3), (-1, 9))


def draw_bite(c):
    for side in (-1, 1):
        for hip_x, foot_x in ((2, -1), (-3, -8), (-8, -15)):
            draw_leg(c, side, hip_x, foot_x)
        draw_claw(c, side, 14, 9, 0)
    draw_mouth(c, 10, 17, 18)
    draw_shell(c, -2, 18, 24)
    for side in (-1, 1):
        draw_eye(c, side, (-5, 3), (5, 9))


def draw_blood(c, spots):
    for x, y, r in spots:
        blob(c, x, y, r * 2 + 2, r * 2 + 1, BLOOD_DK, False)
    for x, y, r in spots:
        blob(c, x, y, r * 2 - 1, r * 2 - 2, BLOOD, False)
    for x, y, r in spots[1:]:
        line(c, (x - r * 0.5, y - r * 0.4), (x, y - r * 0.5), BLOOD_LT)


def draw_dying(c, stage):
    draw_blood(c, [(0, 0, 10 + 2 * stage), (-10, 9, 3 + stage),
                   (10, -9, 3 + stage), (9, 10, 3 + stage)])
    for side in (-1, 1):
        for hip_x, foot_x in ((2, 7), (-3, -2), (-8, -13)):
            draw_leg(c, side, hip_x, foot_x, 18 - 3 * stage)
        draw_claw(c, side, 8 - stage, 14 + stage, 3)
    draw_mouth(c, 6, 11, 15)
    draw_shell(c, -4, 17 - stage, 25 - 2 * stage)
    line(c, (-10, -3), (-5, 1), OUTLINE)        # cracks spread over the shell
    line(c, (-5, 1), (-7, 6), OUTLINE)
    if stage:
        line(c, (-5, 1), (1, -5), OUTLINE)
    for side in (-1, 1):
        draw_eye(c, side, (-6, 3), (3, 9 + stage), "dead")


def draw_remains(c):
    draw_blood(c, [(0, 0, 12), (-12, 8, 5), (-9, -11, 5), (12, -8, 6),
                   (9, 12, 5), (19, 5, 2), (-19, -4, 2), (-1, 18, 2)])
    # Loose legs and a severed claw
    limb(c, [(-8, -10), (-13, -14), (-17, -11)], LEG)
    limb(c, [(-10, 9), (-15, 13), (-14, 17)], LEG)
    limb(c, [(1, 13), (6, 17)], LEG)
    draw_mouth(c, 6, 10, 13)
    # The shell has broken in two, with the insides showing between
    blob(c, -4, 1, 14, 17, MOUTH)
    blob(c, -5, -6, 14, 10, SHELL_DK)
    blob(c, -5, -6, 11, 7, SHELL, False)
    blob(c, -6, -7, 5, 3, SHELL_LT, False)
    blob(c, -5, 7, 15, 9, SHELL_DK)
    blob(c, -5, 7, 12, 6, SHELL, False)
    for x in (-9, -6, -3, 0):
        dot(c, x, -1, SHELL_HI)
        dot(c, x + 1, 2, SHELL_HI)
    blob(c, 13, 11, 9, 7, SHELL)
    limb(c, [(16, 10), (20, 8)], SHELL_LT)
    limb(c, [(16, 13), (20, 14)], SHELL_LT)
    draw_eye(c, -1, (5, 6), (12, 10), "dead")
    draw_eye(c, 1, (3, 5), (5, 9), "dead")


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
         draw_bite][i - WALK_FRAMES](c)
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
