"""Draws assets/soldier_walk.png: an 8-frame, top-view walk cycle, followed by
one frame of the soldier lying dead.

Each frame is FRAME x FRAME pixels, laid out left to right, on a transparent
background. The soldier faces right (+x) and is centered on the frame, so
rotating a frame about its center turns the soldier in place.

Run `python make_soldier_sheet.py` again after changing colors or sizes.
"""
import math
import os
import random

import pygame

FRAME = 96      # output frame size in pixels
FRAMES = 8
UNITS = 96      # the drawing coordinates below assume a 96-unit frame
SS = 8          # supersampling factor, for smooth edges
SCALE = FRAME * SS / UNITS
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                   "assets", "soldier_walk.png")

OUTLINE = (22, 18, 16)
ARMOR = (98, 96, 88)
ARMOR_LT = (128, 123, 110)
ARMOR_DK = (64, 60, 55)
SUIT = (46, 43, 40)
SUIT_LT = (68, 62, 55)
BOOT = (82, 68, 54)
BOOT_LT = (116, 98, 78)
ACCENT = (158, 88, 42)
GLOW = (84, 158, 150)
GLOW_LT = (160, 205, 190)
GUN = (52, 48, 45)
GUN_LT = (98, 90, 82)
RUST_DK = (84, 46, 28)
RUST = (134, 70, 34)
RUST_LT = (172, 98, 48)
GRIME = (58, 50, 42)
BLOOD_DK = (68, 34, 28)
BLOOD = (88, 38, 32)
BARE = (168, 162, 148)     # metal showing through scratched paint


class Canvas:
    """Draws in units, with (0, 0) at the frame center and +x forward."""

    def __init__(self):
        size = FRAME * SS
        self.surf = pygame.Surface((size, size), pygame.SRCALPHA)
        # Clear pixels carry the outline color, so edges blend without a halo.
        self.surf.fill((*OUTLINE, 0))

    def _px(self, p):
        return ((p[0] + UNITS / 2) * SCALE, (p[1] + UNITS / 2) * SCALE)

    def _fill(self, pts, r, color):
        pts = [self._px(p) for p in pts]
        r *= SCALE
        if len(pts) > 2:
            pygame.draw.polygon(self.surf, color, pts)
        for i, a in enumerate(pts):
            b = pts[(i + 1) % len(pts)]
            pygame.draw.circle(self.surf, color, a, r)
            length = math.dist(a, b)
            if length:
                nx = (b[1] - a[1]) / length * r
                ny = (a[0] - b[0]) / length * r
                pygame.draw.polygon(self.surf, color, [
                    (a[0] + nx, a[1] + ny), (b[0] + nx, b[1] + ny),
                    (b[0] - nx, b[1] - ny), (a[0] - nx, a[1] - ny)])

    def shape(self, pts, r, color, outline=1.3):
        """Convex shape through pts, grown by r (1 pt: disc, 2: capsule)."""
        if outline:
            self._fill(pts, r + outline, OUTLINE)
        self._fill(pts, r, color)

    def box(self, x0, y0, x1, y1, r, color, outline=1.3, rot=0.0):
        pts = [(x0 + r, y0 + r), (x1 - r, y0 + r),
               (x1 - r, y1 - r), (x0 + r, y1 - r)]
        self.shape([turn(p, rot) for p in pts], r, color, outline)

    def rust(self, x, y, size, seed, rot=0.0):
        """Ragged rust patch. The seed fixes its shape, so a patch looks the
        same in every frame and moves with the part it sits on."""
        rng = random.Random(seed)
        spots = [(rng.uniform(-1, 1) * size, rng.uniform(-1, 1) * size,
                  rng.uniform(0.35, 0.65) * size) for _ in range(7)]
        for color, grow in ((RUST_DK, 1.0), (RUST, 0.68), (RUST_LT, 0.28)):
            for dx, dy, r in spots:
                self.shape([turn((x + dx, y + dy), rot)], r * grow, color, 0)

    def scratch(self, x0, y0, x1, y1, color=BARE, rot=0.0):
        self.shape([turn((x0, y0), rot), turn((x1, y1), rot)], 0.35, color, 0)

    def finish(self):
        return pygame.transform.smoothscale(self.surf, (FRAME, FRAME))


def turn(p, a):
    c, s = math.cos(a), math.sin(a)
    return (p[0] * c - p[1] * s, p[0] * s + p[1] * c)


def draw_leg(c, side, phase):
    foot_x = 1 + 20 * math.sin(phase)
    lift = max(0.0, math.cos(phase))    # foot is in the air swinging forward
    y = side * 12
    w = 4.6 + 0.6 * lift                # nearer the camera, so a bit bigger
    c.shape([(-2, y), (foot_x - 1, y)], 4.4, SUIT)
    c.box(foot_x - 8, y - w, foot_x + 9 + lift, y + w, 3.8, BOOT)
    c.box(foot_x + 3, y - w + 1.4, foot_x + 7.6 + lift, y + w - 1.4, 2,
          BOOT_LT, 0)
    c.shape([(foot_x - 5, y - 2), (foot_x - 3, y + 1.5)], 1.6, GRIME, 0)
    c.rust(foot_x + 6, y + side * 1.5, 1.3, 40 + side)


def draw_arm(c, shoulder, elbow, hand):
    c.shape([shoulder, elbow], 4.2, SUIT_LT)
    c.shape([elbow, hand], 3.7, ARMOR)
    c.shape([elbow, hand], 1.3, ARMOR_LT, 0)
    for t, size, seed in ((0.25, 1.9, 51), (0.62, 1.3, 52)):
        c.rust(elbow[0] + (hand[0] - elbow[0]) * t,
               elbow[1] + (hand[1] - elbow[1]) * t, size, seed)


def draw_gun(c, dx):
    y = 9
    c.box(4 + dx, y - 2.6, 16 + dx, y + 2.6, 1.5, GUN)          # stock
    c.box(33 + dx, y - 1.5, 44 + dx, y + 1.5, 0.6, GUN_LT)      # barrel
    c.box(13 + dx, y - 3.8, 36 + dx, y + 3.8, 1.6, GUN)         # body
    c.box(16 + dx, y - 1.3, 33 + dx, y + 1.3, 1.2, GLOW, 0.7)   # energy cell
    c.box(18 + dx, y - 0.5, 31 + dx, y + 0.5, 0.5, GLOW_LT, 0)
    c.box(41 + dx, y - 2.6, 45 + dx, y + 2.6, 0.8, GUN)         # muzzle
    c.rust(35 + dx, y - 1.5, 1.4, 61)
    c.rust(43 + dx, y + 0.8, 1.2, 62)


def draw_frame(i):
    phase = 2 * math.pi * i / FRAMES
    swing = math.sin(phase)
    twist = -math.radians(8) * swing     # shoulders counter the stride
    dx = 0.8 * math.cos(2 * phase)      # small bob, twice per cycle
    c = Canvas()

    draw_leg(c, -1, phase)
    draw_leg(c, 1, phase + math.pi)

    # Power pack
    c.box(-19, -8, -6, 8, 3, ARMOR_DK, rot=twist)
    for s in (-1, 1):
        c.shape([turn((-16, s * 5), twist), turn((-10, s * 5), twist)], 2.6,
                ARMOR)
    c.box(-18, -1.4, -11, 1.4, 1.3, GLOW, 0.8, rot=twist)

    c.rust(-15, -5.5, 1.9, 11, twist)
    c.rust(-12, 5, 1.6, 12, twist)

    # Torso
    c.box(-9, -17, 10, 17, 7, ARMOR_DK, rot=twist)
    c.box(-6, -13, 7.5, 13, 5, ARMOR, 0, rot=twist)

    # Arms and gun; the gun keeps pointing straight ahead
    draw_arm(c, turn((2, 18), twist), (9 + dx, 21), (14 + dx, 12))
    draw_gun(c, dx)
    draw_arm(c, turn((2, -18), twist), (17 + dx, -13), (26 + dx, 5))
    c.shape([(27 + dx, 6)], 3.4, SUIT_LT)       # front glove
    c.shape([(14 + dx, 12.5)], 3.2, SUIT_LT)    # trigger glove

    # Shoulder plates
    for s in (-1, 1):
        c.box(-8, s * 19 - 6.5, 8, s * 19 + 6.5, 5.5, ARMOR, rot=twist)
        c.box(-5, s * 19 - 3.8, 5, s * 19 + 3.8, 3.5, ARMOR_LT, 0, rot=twist)
        c.box(-1.6, s * 19 - 5.8, 1.6, s * 19 + 5.8, 0.8, ACCENT, 0, rot=twist)

    # Shoulder plate wear, different on each side
    c.rust(-4, -22, 2.5, 21, twist)
    c.rust(4.5, -16, 1.7, 22, twist)
    c.rust(3.5, 21.5, 2.7, 23, twist)
    c.rust(-5, 16.5, 1.5, 24, twist)
    c.scratch(2.5, -22.5, 5.5, -20, rot=twist)
    c.scratch(-5.5, 21, -2.5, 22.5, rot=twist)
    c.scratch(-4.5, 19.5, -2.5, 20.5, rot=twist)

    # Helmet: visor at the front, crest along the top
    c.shape([(-1, 0), (2, 0)], 10.2, ARMOR)
    c.shape([(6.5, -5), (9.3, 0), (6.5, 5)], 2.3, GLOW, 1)
    c.shape([(8, -3.4), (9.6, -0.8)], 0.8, GLOW_LT, 0)
    c.shape([(-2.5, 0), (-0.5, 0)], 6.2, ARMOR_LT, 0)
    c.box(-10, -1.5, 3, 1.5, 1.2, ACCENT, 0)

    # Helmet wear: rust, a grime smear, scratches, chips in the crest stripe
    c.shape([(-7, 5), (-3, 7.2)], 1.3, GRIME, 0)
    c.rust(-5.5, -5.5, 2.5, 31)
    c.rust(1.5, 6.3, 1.9, 32)
    c.rust(-9, 1.5, 1.4, 33)
    c.shape([(-4.5, 1), (-3.5, 1.3)], 0.8, ARMOR_LT, 0)
    c.shape([(0.5, -1.2)], 0.8, ARMOR_LT, 0)
    c.scratch(-1, -6.5, 2.5, -4.5)
    c.scratch(-0.5, -5, 1.5, -3.8)
    return c.finish()


def draw_fallen():
    c = Canvas()
    for x, y, r in ((-6, 4, 13), (5, -9, 10), (12, 8, 8), (-17, -6, 6)):
        c.shape([(x, y)], r, BLOOD_DK, 0)
    for x, y, r in ((-6, 4, 9), (5, -9, 6), (12, 8, 5)):
        c.shape([(x, y)], r, BLOOD, 0)

    # Legs sprawled out behind
    for hip, knee, toe in (((-10, -6), (-21, -13), (-31, -11)),
                           ((-10, 6), (-22, 9), (-30, 17))):
        c.shape([hip, knee], 4.4, SUIT)
        c.shape([knee, toe], 4, SUIT_LT)
        c.shape([toe, (toe[0] - 4, toe[1])], 4.2, BOOT)

    c.box(-16, -8, -5, 8, 3, ARMOR_DK, rot=0.3)
    c.box(-10, -14, 9, 14, 7, ARMOR_DK, rot=0.2)
    c.box(-7, -10, 6, 10, 5, ARMOR, 0, rot=0.2)

    # Arms flung wide, with the gun just out of reach
    draw_arm(c, (3, -15), (12, -23), (24, -24))
    draw_arm(c, (-2, 16), (6, 26), (17, 25))
    c.shape([(25, -24)], 3.2, SUIT_LT)
    c.shape([(18, 25)], 3.2, SUIT_LT)
    c.shape([(20, 12), (31, 5)], 3.2, GUN)
    c.shape([(31, 5), (39, 0)], 1.4, GUN_LT)
    c.shape([(23, 10), (29, 6.3)], 1.1, OUTLINE, 0)     # cell gone dark

    for x, y in ((3, -16), (-3, 17)):
        c.shape([(x - 2, y), (x + 2, y)], 5.5, ARMOR)
        c.shape([(x - 1, y), (x + 1, y)], 3.2, ARMOR_LT, 0)
    c.rust(1, -17, 2.4, 21)
    c.rust(-4, 18, 2.2, 23)

    # Helmet, turned to one side, with a dark visor
    c.shape([(10, 3), (12, 4)], 9.6, ARMOR)
    c.shape([(14, 9), (18, 7), (19, 3)], 2.2, SUIT, 1)
    c.shape([(8, 1), (10, 2)], 5.6, ARMOR_LT, 0)
    c.rust(6, 0, 2.5, 31)
    c.scratch(9, -2, 13, 0)
    return c.finish()


def main():
    sheet = pygame.Surface((FRAME * (FRAMES + 1), FRAME), pygame.SRCALPHA)
    for i in range(FRAMES):
        sheet.blit(draw_frame(i), (i * FRAME, 0),
                   special_flags=pygame.BLEND_RGBA_ADD)
    sheet.blit(draw_fallen(), (FRAMES * FRAME, 0),
               special_flags=pygame.BLEND_RGBA_ADD)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    pygame.image.save(sheet, OUT)
    print(f"Wrote {OUT} ({sheet.get_width()}x{sheet.get_height()})")


if __name__ == "__main__":
    main()
