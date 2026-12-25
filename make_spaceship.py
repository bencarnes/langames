"""Draws assets/spaceship.png: a crashed spaceship, seen from above, in the
scorched trench it plowed on the way in.

The ship faces right (+x) and is centered on the image, so the game can rotate
it. The game treats the body as solid, but not the wings or the debris, which
lie flat. If you change the body's shape, change the Ship class in
monster_shooter.py to match.

Run `python make_spaceship.py` again after changing colors or shapes.
"""
import math
import os
import random

import pygame

from make_ground import (CRACK, DIRT, DITHER, METAL_DK, METAL_LT, OOZE,
                         OOZE_LT, PIXEL_SIZE, RUST, layered_noise)

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                   "assets", "spaceship.png")

WIDTH, HEIGHT = 330, 170        # in art pixels
SEED = 3

OUTLINE = (24, 25, 28)
# Hull plating, from shadow to highlight
HULL = [(58, 62, 66), (80, 85, 88), (104, 109, 110), (130, 134, 132),
        (156, 158, 152)]
STRIPE = (134, 62, 44)
STRIPE_DK = (96, 48, 38)
INSIDE = (34, 32, 36)
GLASS_DK = (34, 58, 60)
EMBER = (214, 112, 48)

TAIL, NOSE = -85, 85    # the ends of the body, measured from the middle
BODY_WIDTH = 22         # from the middle to each side


def spot(x, y):
    """Where a point measured from the middle of the ship is on the image."""
    return round(WIDTH / 2 + x), round(HEIGHT / 2 + y)


def body_width(x):
    if x < TAIL + 12:
        return BODY_WIDTH - 4
    if x < 15:
        return BODY_WIDTH
    return BODY_WIDTH * max(0, 1 - ((x - 15) / (NOSE - 15)) ** 2.3) ** 0.7


def pick(colors, level, x, y):
    """The color for a level from 0 to 1, dithered between neighbors."""
    level = level * (len(colors) - 1) + (DITHER[y % 4][x % 4] / 16 - 0.5) * 0.7
    return colors[max(0, min(len(colors) - 1, round(level)))]


def draw_trench(c, rng):
    """Burnt, churned-up dirt: a long skid behind, and a heap at the nose."""
    rough = layered_noise(rng, (13, 5))
    for py in range(HEIGHT):
        for px in range(WIDTH):
            x, y = px - WIDTH / 2, py - HEIGHT / 2
            wobble = (rough(px, py) - 0.5) * 26
            # Scorched all around the ship, fading out
            burn = 1.15 - math.hypot(x / 125, (y + wobble) / 62)
            if x < 0:       # the skid, narrower and fainter farther back
                burn = max(burn, min(1, (160 + x) / 60)
                           * (1.3 - abs(y + wobble * 0.5) / 26))
            if burn * 0.9 > (DITHER[py % 4][px % 4] + 1) / 16:
                c.set_at((px, py), (*OUTLINE, 135))
            # Dirt shoved up in front of the nose
            ahead = math.hypot(x - 52, y * 1.25) + wobble * 0.5
            if x > 45 and 32 < ahead < 45:
                c.set_at((px, py), pick(DIRT, 1.1 - (ahead - 32) / 13, px, py))


def draw_plate(c, rng, points, rust=0.6):
    """A flat piece of hull, such as a wing."""
    piece = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
    points = [spot(*p) for p in points]
    area = pygame.draw.polygon(piece, HULL[2], points)
    grime = layered_noise(rng, (12, 5))
    for y in range(area.top, area.bottom):
        for x in range(area.left, area.right):
            if not piece.get_at((x, y)).a:
                continue
            dirty = grime(x, y)
            if dirty > rust:
                color = rng.choice(RUST)
            else:
                color = pick(HULL, 0.62 - dirty * 0.5, x, y)
            if x % 17 == 0 or y % 15 == 0:      # seams
                color = METAL_DK
            piece.set_at((x, y), color)
    pygame.draw.polygon(piece, OUTLINE, points, 1)
    shadow = pygame.mask.from_surface(piece).to_surface(
        setcolor=(*OUTLINE, 150), unsetcolor=(0, 0, 0, 0))
    c.blit(shadow, (2, 3))
    c.blit(piece, (0, 0))


def draw_wings(c, rng):
    draw_plate(c, rng, [(22, -16), (-34, -66), (-56, -66), (-54, -16)])
    pygame.draw.line(c, STRIPE, spot(-36, -62), spot(-53, -62), 3)
    # The other one snapped off, and its tip landed nearby
    draw_plate(c, rng, [(18, 16), (-2, 35), (-9, 30), (-15, 41), (-23, 33),
                        (-31, 40), (-52, 16)])
    draw_plate(c, rng, [(12, 52), (2, 58), (-3, 68), (-27, 76), (-31, 65),
                        (-14, 60), (-10, 53)])
    pygame.draw.line(c, STRIPE, spot(-27, 72), spot(-13, 67), 2)


def draw_engines(c):
    for y in (-11, 0, 11):
        x0, y0 = spot(TAIL - 9, y - 4)
        pygame.draw.rect(c, OUTLINE, (x0, y0, 13, 9))
        pygame.draw.rect(c, HULL[0], (x0 + 1, y0 + 1, 12, 7))
        pygame.draw.line(c, HULL[2], (x0 + 2, y0 + 2), (x0 + 11, y0 + 2))
        pygame.draw.rect(c, INSIDE, (x0 + 1, y0 + 2, 2, 5))


def draw_body(c, rng):
    grime = layered_noise(rng, (18, 7, 4))
    for x in range(TAIL, NOSE + 1):
        width = body_width(x)
        for y in range(-round(width), round(width) + 1):
            px, py = spot(x, y)
            across = y / (width or 1)
            if abs(y) >= round(width) or x in (TAIL, NOSE):
                c.set_at((px, py), OUTLINE)
                continue
            # Rounded, and lit from above
            light = 0.95 - abs(across + 0.35) * 0.72
            dirty = grime(px, py)
            light -= max(0, dirty - 0.45) * 1.3
            light -= max(0, (-35 - x) / 50) * 0.3       # sooty tail
            color = pick(HULL, light, px, py)
            if 22 <= x <= 28:
                color = STRIPE if across < 0.35 else STRIPE_DK
            if dirty > 0.64 and rng.random() < 0.85:
                color = rng.choice(RUST)
            if x in (-73, -46, -18, 12, 38) or (x < 38 and y in (-13, 13)):
                color = METAL_DK        # seams
            c.set_at((px, py), color)
    for x in range(-70, 36, 6):         # rivets
        for y in (-15, 11):
            c.set_at(spot(x, y), HULL[4] if y < 0 else METAL_LT)
    for x in range(-66, -52, 3):        # vent
        pygame.draw.line(c, OUTLINE, spot(x, -6), spot(x, 5))


def draw_cockpit(c):
    x, y = spot(44, -9)
    pygame.draw.ellipse(c, OUTLINE, (x, y, 27, 19))
    pygame.draw.ellipse(c, GLASS_DK, (x + 1, y + 1, 25, 17))
    pygame.draw.ellipse(c, OOZE, (x + 3, y + 2, 21, 12))
    pygame.draw.line(c, OOZE_LT, (x + 8, y + 4), (x + 16, y + 4))
    pygame.draw.line(c, OUTLINE, (x + 9, y + 1), (x + 9, y + 17))
    # Smashed on one side
    for end in ((14, 14), (22, 13), (23, 6), (15, 5), (12, 9)):
        pygame.draw.line(c, OUTLINE, (x + 18, y + 10), (x + end[0], y + end[1]))
    pygame.draw.circle(c, OUTLINE, (x + 18, y + 10), 2)


def draw_breach(c, rng):
    """A hole torn in the side, with the ribs showing and embers inside."""
    edge = []
    for i in range(18):
        angle = i * math.tau / 18
        r = 1 if i % 2 else 0.68
        r *= rng.uniform(0.85, 1.1)
        edge.append(spot(-18 + math.cos(angle) * 21 * r,
                         4 + math.sin(angle) * 12 * r))
    hole = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
    area = pygame.draw.polygon(hole, INSIDE, edge)
    for y in range(area.top, area.bottom):
        for x in range(area.left, area.right):
            if hole.get_at((x, y)).a:
                if x % 8 < 2:
                    hole.set_at((x, y), HULL[0])
                elif rng.random() < 0.05:
                    hole.set_at((x, y), EMBER)
    pygame.draw.polygon(hole, OUTLINE, edge, 2)
    c.blit(hole, (0, 0))
    for a, b in zip(edge[9:], edge[10:]):       # bent metal catching the light
        pygame.draw.line(c, HULL[4], (a[0], a[1] - 1), (b[0], b[1] - 1))


def draw_debris(c, rng):
    for _ in range(46):
        x, y = spot(rng.uniform(-140, 70), rng.choice((-1, 1)) * rng.uniform(26, 70))
        w, h = rng.randint(1, 5), rng.randint(1, 4)
        pygame.draw.rect(c, CRACK, (x, y + 1, w + 1, h))
        pygame.draw.rect(c, rng.choice(HULL[:4] + RUST), (x, y, w, h))


def main():
    rng = random.Random(SEED)
    c = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
    draw_trench(c, rng)
    draw_debris(c, rng)
    draw_wings(c, rng)
    draw_engines(c)
    draw_body(c, rng)
    draw_breach(c, rng)
    draw_cockpit(c)
    image = pygame.transform.scale_by(c, PIXEL_SIZE)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    pygame.image.save(image, OUT)
    print(f"Wrote {OUT} ({image.get_width()}x{image.get_height()})")


if __name__ == "__main__":
    main()
