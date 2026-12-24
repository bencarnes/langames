"""Draws assets/squiggle.png: a little one-eyed squiggle of a snake, seen from
above.

The frames are in the same order as in make_monster_sheet.py, whose drawing
helpers this uses, so the game can animate all the monsters the same way.

Run `python make_squiggle_sheet.py` again after changing colors or shapes.
"""
import math
import os

import pygame

from make_monster_sheet import (ART, EYE, EYE_SHADE, FRAMES, IRIS, MOUTH,
                                OUTLINE, PIXEL_SIZE, TOOTH, WALK_FRAMES, blob,
                                dot, line)

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                   "assets", "squiggle.png")

SKIN = (104, 84, 122)
SKIN_LT = (140, 118, 152)
SKIN_DK = (72, 58, 90)
GOO = (112, 98, 52)
GOO_DK = (82, 72, 42)
GOO_LT = (146, 130, 76)

HEAD_X = 8
TAIL_X = -15


def squiggle(phase, height=4.0, head_x=HEAD_X, tail_x=TAIL_X):
    """Points along the body from tail to head, as (x, y, radius)."""
    points = []
    for i in range(41):
        t = i / 40
        x = tail_x + (head_x - tail_x) * t
        # Waves run from head to tail; the head itself stays fairly steady
        y = height * (1 - 0.75 * t ** 3) * math.sin(phase + t * 3.4 * math.pi)
        points.append((x, y, 0.8 + 1.9 * min(1, t * 1.8)))
    return points


def draw_body(c, points):
    for grow, color in ((1, OUTLINE), (0, SKIN)):
        for x, y, r in points:
            pygame.draw.circle(c, color, (ART / 2 + x, ART / 2 + y), r + grow)
    for i, (x, y, r) in enumerate(points[6:-4]):
        if i % 6 < 2:       # bands
            line(c, (x, y - r + 1), (x, y + r - 1), SKIN_DK)
        else:
            dot(c, x, y - 1, SKIN_LT)


def draw_head(c, x, y, mood="angry", gape=0):
    if gape:
        blob(c, x + 4, y, 5 + gape, 7 + gape, MOUTH)
        for side in (-1, 1):
            line(c, (x + 5 + gape / 2, y + side * (2 + gape / 2)),
                 (x + 6 + gape / 2, y + side * (1 + gape / 2)), TOOTH)
    blob(c, x, y, 11, 11, SKIN)
    blob(c, x - 2, y - 2, 5, 4, SKIN_LT, False)
    blob(c, x + 1, y, 7, 7, EYE_SHADE)
    blob(c, x + 1, y, 6, 6, EYE, False)
    if mood == "angry":
        blob(c, x + 2, y, 4, 4, IRIS, False)
        blob(c, x + 2, y, 2, 2, OUTLINE, False)
        for side in (-1, 1):
            line(c, (x - 2, y + side * 2), (x, y + side * 3), SKIN_DK)
    else:
        color = MOUTH if mood == "hurt" else OUTLINE
        line(c, (x - 1, y - 2), (x + 2, y + 1), color)
        line(c, (x + 2, y - 2), (x - 1, y + 1), color)


def draw_snake(c, points, mood="angry", gape=0):
    draw_body(c, points)
    x, y, _ = points[-1]
    draw_head(c, x, y, mood, gape)


def draw_goo(c, spots):
    for x, y, r in spots:
        blob(c, x, y, r * 2 + 2, r * 2 + 1, GOO_DK, False)
    for x, y, r in spots:
        blob(c, x, y, r * 2 - 1, r * 2 - 2, GOO, False)
    for x, y, r in spots[::2]:
        line(c, (x - r * 0.5, y - r * 0.4), (x, y - r * 0.5), GOO_LT)


def draw_remains(c):
    draw_goo(c, [(0, 1, 6), (-9, -3, 4), (8, 4, 5), (-4, 8, 2),
                 (13, -5, 2), (-14, 5, 2)])
    # Burst into two limp pieces, with the eye popped out
    draw_body(c, squiggle(0.5, 3, -4, -15))
    draw_body(c, [(x, y + 4, r) for x, y, r in squiggle(2.5, 2, 9, 1)])
    blob(c, -3, 0, 3, 4, MOUTH)
    blob(c, 2, 4, 3, 4, MOUTH)
    blob(c, 9, -4, 7, 7, EYE_SHADE)
    blob(c, 9, -4, 6, 6, EYE, False)
    line(c, (7, -6), (10, -3), OUTLINE)
    line(c, (10, -6), (7, -3), OUTLINE)


def draw_frame(i):
    c = pygame.Surface((ART, ART), pygame.SRCALPHA)
    if i < WALK_FRAMES:
        draw_snake(c, squiggle(2 * math.pi * i / WALK_FRAMES))
    elif i == WALK_FRAMES:              # hurt: bunched up
        draw_snake(c, squiggle(1, 6.5, 5, -10), "hurt", 2)
    elif i == WALK_FRAMES + 1:          # dying
        draw_goo(c, [(0, 0, 4), (6, 4, 3)])
        draw_snake(c, squiggle(2, 6, 6, -11), "dead", 1)
    elif i == WALK_FRAMES + 2:
        draw_goo(c, [(0, 1, 6), (7, 4, 4), (-8, -3, 3)])
        draw_snake(c, squiggle(2.6, 3, 7, -13), "dead", 1)
    elif i == WALK_FRAMES + 3:
        draw_remains(c)
    elif i == WALK_FRAMES + 4:          # windup: coiled like a spring
        draw_snake(c, squiggle(0, 7, 2, -10), gape=2)
    else:                               # bite: stretched out straight
        draw_snake(c, squiggle(0, 1.5, 13, -13), gape=4)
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
