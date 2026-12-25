"""Draws assets/ground.png: the grimy surface of an alien planet, seen from
above, littered with the half-buried wreckage of some old outpost.

It fills the whole arena. Everything on it is flat and muted, since nothing
here blocks the way, and the soldiers and monsters have to stand out.

Run `python make_ground.py` again after changing colors or shapes. Change SEED
to get a different stretch of terrain.
"""
import math
import os
import random

import pygame

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                   "assets", "ground.png")

PIXEL_SIZE = 2          # same as the monsters
WIDTH, HEIGHT = 768, 432        # in art pixels; the arena is 1536x864
SEED = 7

# Ashy dirt, from the low spots to the high ones
DIRT = [(66, 66, 68), (76, 75, 75), (86, 84, 82), (96, 93, 89), (106, 102, 96)]
CRACK = (48, 47, 51)
CRACK_LT = (112, 108, 101)
PEBBLES = [(118, 114, 107), (58, 57, 60)]
METAL = (82, 88, 92)
METAL_LT = (108, 114, 116)
METAL_DK = (52, 56, 61)
RUST = [(104, 74, 56), (120, 80, 54), (86, 64, 54)]
OOZE_EDGE = (50, 58, 58)
OOZE = (54, 86, 84)
OOZE_LT = (76, 122, 116)

# 4x4 ordered dither, for old-school blending between two shades
DITHER = [[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]


class Noise:
    """Smooth random bumps, from 0 to 1, about `size` pixels apart."""

    def __init__(self, rng, size):
        self.size = size
        self.grid = [[rng.random() for _ in range(WIDTH // size + 3)]
                     for _ in range(HEIGHT // size + 3)]

    def at(self, x, y):
        col, fx = divmod(x / self.size, 1)
        row, fy = divmod(y / self.size, 1)
        col, row = int(col), int(row)
        fx, fy = fx * fx * (3 - 2 * fx), fy * fy * (3 - 2 * fy)
        top, bottom = self.grid[row], self.grid[row + 1]
        a = top[col] + (top[col + 1] - top[col]) * fx
        b = bottom[col] + (bottom[col + 1] - bottom[col]) * fx
        return a + (b - a) * fy


def layered_noise(rng, sizes):
    """Adds finer and finer noise, each layer half as strong as the last."""
    layers = [(Noise(rng, size), 0.5 ** i) for i, size in enumerate(sizes)]
    total = sum(weight for _, weight in layers)
    return lambda x, y: sum(n.at(x, y) * w for n, w in layers) / total


def craters(rng):
    """Shallow dents, as (x, y, radius)."""
    spots = [(104, 92, 27), (610, 318, 36), (398, 52, 15), (236, 338, 19),
             (478, 226, 23), (716, 150, 17), (300, 176, 12)]
    for _ in range(40):
        spots.append((rng.randrange(WIDTH), rng.randrange(HEIGHT),
                      rng.randint(3, 8)))
    return spots


def crater_height(x, y, spots, wobble):
    """How much the craters raise or lower the ground, lit from the top left."""
    height = 0
    for cx, cy, r in spots:
        dx, dy = x - cx, y - cy
        if abs(dx) > r * 1.5 or abs(dy) > r * 1.5:
            continue
        d = math.hypot(dx, dy) / r + (wobble - 0.5) * 0.5
        toward_light = -(dx + dy) / (math.hypot(dx, dy) * 1.42 or 1)
        if d < 0.75:
            height -= 0.13
        elif d < 1:             # inner wall: the side near the light is dark
            height -= 0.08 + 0.22 * toward_light
        elif d < 1.2:           # rim
            height += 0.06 + 0.14 * toward_light
    return height


def draw_dirt(c, rng):
    terrain = layered_noise(rng, (75, 34, 15, 6))
    rough = layered_noise(rng, (9, 4))
    spots = craters(rng)
    for y in range(HEIGHT):
        for x in range(WIDTH):
            h = (terrain(x, y) - 0.5) * 1.7 + 0.5
            h += crater_height(x, y, spots, rough(x, y))
            h += (rng.random() - 0.5) * 0.08        # grit
            level = h * (len(DIRT) - 1) + (DITHER[y % 4][x % 4] / 16 - 0.5) * 0.6
            c.set_at((x, y), DIRT[max(0, min(len(DIRT) - 1, round(level)))])


def draw_crack(c, rng, x, y, angle, length, branches=True):
    for i in range(length):
        spot = (round(x), round(y))
        c.set_at((spot[0] + 1, spot[1] + 1), CRACK_LT)
        c.set_at(spot, CRACK)
        if branches and i < length * 0.5:       # wider where it starts
            c.set_at((spot[0] + 1, spot[1]), CRACK)
        if branches and rng.random() < 0.05:
            draw_crack(c, rng, x, y, angle + rng.choice((-1, 1)),
                       rng.randint(6, 18), False)
        angle += rng.uniform(-0.35, 0.35)
        x += math.cos(angle)
        y += math.sin(angle)


def draw_pebbles(c, rng):
    for _ in range(1150):
        x, y = rng.randrange(WIDTH), rng.randrange(HEIGHT)
        c.set_at((x + 1, y + 1), CRACK)
        c.set_at((x, y), rng.choice(PEBBLES))
        if rng.random() < 0.25:
            c.set_at((x + 1, y), PEBBLES[0])


def bury(c, piece, x, y, rng, coverage):
    """Puts wreckage on the ground, with dirt drifted over parts of it."""
    drift = layered_noise(rng, (14, 5))
    for py in range(piece.get_height()):
        for px in range(piece.get_width()):
            color = piece.get_at((px, py))
            edge = DITHER[py % 4][px % 4] / 16 * 0.08
            if color.a and drift(px, py) + edge > coverage:
                c.set_at((x + px, y + py), color)


def weather(piece, rng):
    """Rust blotches and scratches, only where there's already metal."""
    blotches = layered_noise(rng, (10, 4))
    for y in range(piece.get_height()):
        for x in range(piece.get_width()):
            if piece.get_at((x, y)) != METAL:
                continue
            if blotches(x, y) + rng.uniform(-0.05, 0.05) > 0.62:
                piece.set_at((x, y), rng.choice(RUST))
            elif rng.random() < 0.03:
                piece.set_at((x, y), METAL_DK)


def deck_plates(rng, cols, rows, size=22):
    """A patch of riveted floor plates, some of them missing."""
    piece = pygame.Surface((cols * size + 1, rows * size + 1), pygame.SRCALPHA)
    for row in range(rows):
        for col in range(cols):
            if rng.random() < 0.2:
                continue
            rect = pygame.Rect(col * size, row * size, size, size)
            piece.fill(METAL_DK, rect)
            inside = rect.inflate(-2, -2)
            piece.fill(METAL, inside)
            pygame.draw.line(piece, METAL_LT, inside.topleft,
                             (inside.right - 1, inside.top))
            pygame.draw.line(piece, METAL_LT, inside.topleft,
                             (inside.left, inside.bottom - 1))
            for x in (rect.left + 4, rect.right - 5):
                for y in (rect.top + 4, rect.bottom - 5):
                    piece.set_at((x, y), METAL_LT)
                    piece.set_at((x + 1, y + 1), METAL_DK)
            if rng.random() < 0.4:      # vent
                for y in range(rect.top + 8, rect.bottom - 7, 3):
                    pygame.draw.line(piece, METAL_DK, (rect.left + 7, y),
                                     (rect.right - 8, y))
    weather(piece, rng)
    return piece


def hatch(rng, radius=17):
    """A round, sealed hatch."""
    size = radius * 2 + 1
    piece = pygame.Surface((size, size), pygame.SRCALPHA)
    center = (radius, radius)
    pygame.draw.circle(piece, METAL_DK, center, radius)
    pygame.draw.circle(piece, METAL, center, radius - 1)
    pygame.draw.circle(piece, METAL_DK, center, radius - 5)
    pygame.draw.circle(piece, METAL, center, radius - 6)
    for i in range(8):
        angle = math.radians(i * 45 + 22)
        x = round(radius + math.cos(angle) * (radius - 3))
        y = round(radius + math.sin(angle) * (radius - 3))
        piece.set_at((x, y), METAL_LT)
    for i in range(3):
        angle = math.radians(i * 120 + 15)
        end = (radius + math.cos(angle) * (radius - 7),
               radius + math.sin(angle) * (radius - 7))
        pygame.draw.line(piece, METAL_DK, center, end)
    weather(piece, rng)
    return piece


def cable(c, rng, x, y, angle, length):
    """A dead cable, dipping in and out of the dirt."""
    for i in range(length):
        if math.sin(i / 11) > -0.6:
            spot = (round(x), round(y))
            c.set_at((spot[0], spot[1] + 1), CRACK)
            c.set_at(spot, METAL_LT if i % 6 == 0 else METAL_DK)
        angle += math.sin(i / 17) * 0.05 + rng.uniform(-0.04, 0.04)
        x += math.cos(angle)
        y += math.sin(angle)


def draw_ooze(c, rng, cx, cy, radius):
    """A stagnant, faintly glowing puddle."""
    shape = layered_noise(rng, (12, 5))
    for y in range(max(0, cy - radius * 2), min(HEIGHT, cy + radius * 2)):
        for x in range(max(0, cx - radius * 2), min(WIDTH, cx + radius * 2)):
            d = math.hypot(x - cx, (y - cy) * 1.3) / radius
            d += (shape(x, y) - 0.5) * 1.3
            if d < 0.8:
                shiny = 0.42 < d < 0.5 and x + y < cx + cy
                c.set_at((x, y), OOZE_LT if shiny else OOZE)
            elif d < 0.95:
                c.set_at((x, y), OOZE_EDGE)
            elif d < 1.2 and (x + y) % 2:       # damp ground around it
                c.set_at((x, y), OOZE_EDGE)
    for _ in range(radius // 3):                # bubbles
        x = cx + rng.randint(-radius // 3, radius // 3)
        y = cy + rng.randint(-radius // 4, radius // 4)
        c.set_at((x, y), OOZE_LT)


def draw_ground():
    rng = random.Random(SEED)
    c = pygame.Surface((WIDTH, HEIGHT))
    draw_dirt(c, rng)
    for x, y, angle, length in ((0, 250, -0.2, 130), (768, 210, 2.8, 110),
                                (352, 432, -1.3, 95), (250, 0, 1.2, 80),
                                (500, 120, 0.5, 70), (690, 432, -2.0, 60)):
        draw_crack(c, rng, x, y, angle, length)
    cable(c, rng, 570, 80, 2.6, 190)
    cable(c, rng, 100, 340, 0.3, 170)
    cable(c, rng, 420, 300, 0.4, 130)
    bury(c, deck_plates(rng, 5, 4), 560, 26, rng, 0.42)
    bury(c, deck_plates(rng, 4, 3), 24, 310, rng, 0.45)
    bury(c, deck_plates(rng, 3, 2), 440, 366, rng, 0.45)
    bury(c, deck_plates(rng, 2, 2), 196, 40, rng, 0.45)
    bury(c, hatch(rng), 356, 190, rng, 0.33)
    bury(c, hatch(rng, 13), 706, 376, rng, 0.36)
    draw_ooze(c, rng, 560, 214, 19)
    draw_ooze(c, rng, 60, 200, 13)
    draw_ooze(c, rng, 310, 290, 10)
    draw_ooze(c, rng, 470, 100, 8)
    draw_ooze(c, rng, 180, 240, 7)
    draw_pebbles(c, rng)
    return pygame.transform.scale_by(c, PIXEL_SIZE)


def main():
    ground = draw_ground()
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    pygame.image.save(ground, OUT)
    print(f"Wrote {OUT} ({ground.get_width()}x{ground.get_height()})")


if __name__ == "__main__":
    main()
