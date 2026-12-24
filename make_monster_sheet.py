"""Draws assets/monster.png: a blobby one-eyed alien, in the spirit of
Commander Keen but seen from above and in muted colors.

Fourteen frames, laid out left to right on a transparent background:
    0-7   walk cycle, on two feet
    8     hurt
    9-10  dying
    11    remains
    12    rearing back to attack
    13    biting

It's chunky pixel art, drawn on a small canvas and scaled up without
smoothing. The monster faces right (+x) and is centered on the frame, so
rotating a frame about its center turns the monster in place.

Run `python make_monster_sheet.py` again after changing colors or shapes.
"""
import math
import os

import pygame

ART = 48        # art pixels per frame side
PIXEL_SIZE = 2  # output pixels per art pixel
WALK_FRAMES = 8
FRAMES = WALK_FRAMES + 6
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                   "assets", "monster.png")

OUTLINE = (24, 26, 20)
SKIN = (82, 112, 62)
SKIN_LT = (114, 142, 82)
SKIN_HI = (148, 168, 108)
SKIN_DK = (56, 80, 48)
EYE = (206, 200, 176)
EYE_SHADE = (164, 156, 132)
IRIS = (150, 78, 40)
MOUTH = (92, 36, 34)
TOOTH = (200, 190, 156)
FOOT = (142, 116, 62)
FOOT_LT = (172, 146, 86)
SLIME = (72, 92, 40)
SLIME_DK = (52, 68, 34)
SLIME_LT = (116, 134, 64)


def blob(c, x, y, w, h, color, outline=True):
    """Ellipse centered on (x, y), measured from the middle of the frame."""
    rect = pygame.Rect(0, 0, round(w), round(h))
    mid = c.get_width() // 2
    rect.center = (round(mid + x), round(mid + y))
    if outline:
        pygame.draw.ellipse(c, OUTLINE, rect.inflate(2, 2))
    pygame.draw.ellipse(c, color, rect)


def line(c, a, b, color, width=1):
    mid = c.get_width() // 2
    pygame.draw.line(c, color, (round(mid + a[0]), round(mid + a[1])),
                     (round(mid + b[0]), round(mid + b[1])), width)


def dot(c, x, y, color):
    mid = c.get_width() // 2
    c.set_at((round(mid + x), round(mid + y)), color)


def draw_foot(c, x, y):
    blob(c, x, y, 12, 7, FOOT)
    blob(c, x + 2, y, 6, 3, FOOT_LT, False)
    for dy in (-2, 2):      # gaps between the toes
        dot(c, x + 5, y + dy * 0.5, OUTLINE)


def draw_arm(c, x, y, reach):
    blob(c, x, y, 8, 6, SKIN_DK)
    blob(c, x + reach, y * 0.95, 7, 5, SKIN)
    for dy in (-2, 0, 2):
        dot(c, x + reach + 4, y * 0.95 + dy, TOOTH)


def draw_horns(c, x):
    for side in (-1, 1):
        line(c, (x, side * 8), (x - 4, side * 13), OUTLINE, 4)
        line(c, (x, side * 8), (x - 3, side * 12), TOOTH, 2)


def draw_body(c, w, h, x=0):
    blob(c, x, 0, w, h, SKIN_DK)
    blob(c, x, 0, w - 3, h - 3, SKIN, False)
    blob(c, x - 3, -2, w * 0.55, h * 0.6, SKIN_LT, False)
    blob(c, x - 5, -4, w * 0.2, h * 0.2, SKIN_HI, False)
    for wx, wy in ((-8, 4), (-5, 7), (-2, 9), (-9, -1), (1, -10)):
        dot(c, x + wx, wy, SKIN_DK)


def draw_mouth(c, x, size):
    """A toothy underbite, sticking out in front of the eye."""
    blob(c, x, 0, 6 + size, 14 + size, MOUTH)
    for y in (-5, -2, 1, 4):
        dot(c, x + 2 + size // 2, y, TOOTH)
        dot(c, x + 1 + size // 2, y, TOOTH)


def draw_eye(c, x, mood="angry", y=0):
    blob(c, x, y, 12, 13, EYE_SHADE)
    blob(c, x, y, 10, 10, EYE, False)
    if mood == "angry":
        blob(c, x + 3, y, 5, 6, IRIS, False)
        blob(c, x + 3, y, 3, 4, OUTLINE, False)
        dot(c, x + 2, y - 2, EYE)
        # Heavy lids, slanting in toward the front
        for side in (-1, 1):
            line(c, (x - 5, y + side * 3), (x + 1, y + side * 6), SKIN_DK, 2)
    else:
        color = MOUTH if mood == "hurt" else OUTLINE
        line(c, (x - 3, y - 3), (x + 2, y + 2), color, 2)
        line(c, (x + 2, y - 3), (x - 3, y + 2), color, 2)


def draw_walk(c, i):
    phase = 2 * math.pi * i / WALK_FRAMES
    swing = math.sin(phase)
    for side in (-1, 1):
        draw_foot(c, 1 + side * 10 * swing, side * 7)
    for side in (-1, 1):
        draw_arm(c, 3, side * 13, 5 - side * 2.5 * swing)
    draw_horns(c, -6)
    draw_mouth(c, 10, 1)
    # The blob squashes and stretches with each step
    wobble = round(math.cos(2 * phase))
    draw_body(c, 21 - wobble, 23 + wobble, -1)
    draw_eye(c, 3)


def draw_hurt(c):
    for side in (-1, 1):
        draw_foot(c, 8 * side, side * 8)
        draw_arm(c, -1, side * 14, 4)
    draw_horns(c, -7)
    draw_mouth(c, 11, 3)
    draw_body(c, 20, 25, -2)
    draw_eye(c, 2, "hurt")


def draw_windup(c):
    for side in (-1, 1):
        draw_foot(c, 3, side * 8)
        draw_arm(c, -5, side * 14, -2)
    draw_horns(c, -9)
    draw_mouth(c, 8, 3)
    draw_body(c, 19, 26, -4)
    draw_eye(c, 0)


def draw_bite(c):
    for side in (-1, 1):
        draw_foot(c, -7, side * 7)
    draw_horns(c, -4)
    draw_mouth(c, 15, 5)
    for side in (-1, 1):
        draw_arm(c, 7, side * 12, 7)
    draw_body(c, 24, 22, 1)
    draw_eye(c, 6)


def draw_slime(c, spots):
    for x, y, r in spots:
        blob(c, x, y, r * 2 + 2, r * 2 + 1, SLIME_DK, False)
    for x, y, r in spots:
        blob(c, x, y, r * 2 - 1, r * 2 - 2, SLIME, False)
    for x, y, r in spots[1:]:
        line(c, (x - r * 0.5, y - r * 0.4), (x, y - r * 0.5), SLIME_LT)


def draw_dying(c, stage):
    draw_slime(c, [(0, 0, 11 + 2 * stage), (-9, 9, 4 + stage),
                   (9, -10, 4 + stage), (10, 9, 3 + stage)])
    for side in (-1, 1):
        draw_foot(c, 10 * side, side * (10 + stage))
        draw_arm(c, -3, side * (13 + stage), 3)
    draw_horns(c, -7)
    draw_mouth(c, 10, 1)
    draw_body(c, 22 - 2 * stage, 26 - 3 * stage, -1)
    draw_eye(c, 5 + stage, "dead")


def draw_remains(c):
    draw_slime(c, [(0, 0, 13), (-12, 7, 6), (-9, -11, 5), (12, -9, 5),
                   (9, 12, 6), (18, 3, 3), (-19, -3, 2), (1, -17, 2)])
    draw_foot(c, -14, -8)
    draw_foot(c, 7, 13)
    # What's left of the body has gone flat, like a burst balloon
    blob(c, -5, 1, 19, 15, SKIN_DK)
    blob(c, -6, 0, 14, 10, SKIN, False)
    blob(c, -8, -2, 6, 3, SKIN_LT, False)
    line(c, (-10, 4), (-2, 5), OUTLINE)
    line(c, (-2, 5), (1, 2), OUTLINE)
    line(c, (-13, 6), (-17, 10), OUTLINE, 4)
    line(c, (-13, 6), (-16, 9), TOOTH, 2)
    draw_eye(c, 10, "dead", -4)     # rolled out into the slime


def draw_frame(i):
    c = pygame.Surface((ART, ART), pygame.SRCALPHA)
    if i < WALK_FRAMES:
        draw_walk(c, i)
    elif i == WALK_FRAMES:
        draw_hurt(c)
    elif i < WALK_FRAMES + 3:
        draw_dying(c, i - WALK_FRAMES - 1)
    elif i == WALK_FRAMES + 3:
        draw_remains(c)
    elif i == WALK_FRAMES + 4:
        draw_windup(c)
    else:
        draw_bite(c)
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
