import math
import os

import pygame

FPS = 60
GROUND_COLOR = (112, 100, 84)
SOLDIER_SHEET = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "assets", "soldier_walk.png")

# Impact art, in the chunky 16-color EGA style of Commander Keen
PIXEL_SIZE = 3      # screen pixels per art pixel
EGA_COLORS = {
    "b": (0, 0, 170),
    "B": (85, 85, 255),
    "c": (85, 255, 255),
    "W": (255, 255, 255),
}
# The zap when a shot hits something
ZAP_ART = [
    ["....c....",
     ".c.....c.",
     "...BWB...",
     "..BWWWB..",
     "c.WWWWW.c",
     "..BWWWB..",
     "...BWB...",
     ".c.....c.",
     "....c...."],
    ["B...c...B",
     ".c..W..c.",
     "..W...W..",
     ".........",
     "cW.....Wc",
     ".........",
     "..W...W..",
     ".c..W..c.",
     "B...c...B"],
    ["b...B...b",
     ".........",
     ".........",
     ".........",
     "B.......B",
     ".........",
     ".........",
     ".........",
     "b...B...b"],
]


def make_pixel_art(rows):
    image = pygame.Surface((len(rows[0]), len(rows)), pygame.SRCALPHA)
    for y, row in enumerate(rows):
        for x, char in enumerate(row):
            if char != ".":
                image.set_at((x, y), EGA_COLORS[char])
    return pygame.transform.scale_by(image, PIXEL_SIZE)


class Player:
    FRAME_SIZE = 96         # each frame of the spritesheet is 96x96
    FRAME_COUNT = 8
    PIXELS_PER_FRAME = 10   # distance walked per animation frame
    RADIUS = 28             # keeps the body inside the window
    MUZZLE = (45, 9)        # tip of the gun: forward, right of center

    def __init__(self, sprites):
        self.sprites = sprites      # the game's sprites; shots are added here
        self.x = 400
        self.y = 300
        self.angle = 0      # degrees, counterclockwise; 0 faces right
        self.speed = 5      # pixels per update
        self.turn_speed = 4 # degrees per update

        # Needs the display to exist, so create the Player after set_mode()
        sheet = pygame.image.load(SOLDIER_SHEET).convert_alpha()
        size = self.FRAME_SIZE
        self.frames = [sheet.subsurface((i * size, 0, size, size))
                       for i in range(self.FRAME_COUNT)]
        self.anim = 0.0     # position in the walk cycle, in frames

    def update(self):
        keys = pygame.key.get_pressed()
        left = keys[pygame.K_LEFT] or keys[pygame.K_a]
        right = keys[pygame.K_RIGHT] or keys[pygame.K_d]
        up = keys[pygame.K_UP] or keys[pygame.K_w]
        down = keys[pygame.K_DOWN] or keys[pygame.K_s]
        shift = keys[pygame.K_LSHIFT] or keys[pygame.K_RSHIFT]

        # Left/right turn the player, or sidestep while shift is held
        sidestep = 0
        if shift:
            sidestep = right - left
        else:
            self.angle = (self.angle + (left - right) * self.turn_speed) % 360

        # Movement is relative to the way the player faces: x is forward,
        # y is to their right
        move = pygame.Vector2(up - down, sidestep)
        if move:
            move.scale_to_length(self.speed)    # diagonals aren't faster
        backing_up = move.x < 0
        move.rotate_ip(-self.angle)

        old_x, old_y = self.x, self.y
        width, height = pygame.display.get_surface().get_size()
        self.x = pygame.math.clamp(self.x + move.x, self.RADIUS, width - self.RADIUS)
        self.y = pygame.math.clamp(self.y + move.y, self.RADIUS, height - self.RADIUS)

        # Animate by the distance actually covered, so the feet match the ground
        walked = math.hypot(self.x - old_x, self.y - old_y)
        if walked:
            step = walked / self.PIXELS_PER_FRAME
            if backing_up:
                step = -step    # backing up: play the walk in reverse
            self.anim = (self.anim + step) % self.FRAME_COUNT
        else:
            self.anim = 0.0     # frame 0 is the standing pose

        # One shot per press, like Keen; holding space doesn't repeat
        if pygame.key.get_just_pressed()[pygame.K_SPACE]:
            self.shoot()

    def shoot(self):
        muzzle = pygame.Vector2(self.MUZZLE).rotate(-self.angle)
        # Goes first, so it's drawn under the gun and slides out of the barrel
        self.sprites.insert(0, Bullet(self.sprites, self.x + muzzle.x,
                                      self.y + muzzle.y, self.angle))

    def draw(self, screen):
        frame = self.frames[int(self.anim) % self.FRAME_COUNT]
        image = pygame.transform.rotate(frame, self.angle)
        # Rotating changes the image size, so re-center it on the player
        screen.blit(image, image.get_rect(center=(self.x, self.y)))


class Bullet:
    """A phaser bolt: a glowing line with a white-hot core."""
    SPEED = 13              # pixels per update
    LENGTH = 32             # a bit shorter than the soldier's gun
    CORE_RADIUS = 1.5
    GLOW_RADIUS = 9
    GLOW_COLOR = (60, 150, 255)
    CORE_COLOR = (235, 255, 255)

    def __init__(self, sprites, x, y, angle):
        self.sprites = sprites
        self.pos = pygame.Vector2(x, y)     # the front tip of the bolt
        self.direction = pygame.Vector2(1, 0).rotate(-angle)
        self.image = self.make_image(angle)

    def make_image(self, angle):
        # Drawn oversized, then shrunk while rotating, for smooth edges
        scale = 4
        glow = self.GLOW_RADIUS * scale
        width = self.LENGTH * scale + 2 * glow
        image = pygame.Surface((width, 2 * glow), pygame.SRCALPHA)
        image.fill((*self.GLOW_COLOR, 0))

        def line(radius, color):
            rect = pygame.Rect(0, 0, self.LENGTH * scale + 2 * radius, 2 * radius)
            rect.center = image.get_rect().center
            pygame.draw.rect(image, color, rect, border_radius=radius)

        # Each smaller line replaces the middle of the last, so the glow
        # gets stronger toward the core
        core = round(self.CORE_RADIUS * scale)
        for radius in range(glow, core, -1):
            strength = (glow - radius) / (glow - core)
            line(radius, (*self.GLOW_COLOR, round(230 * strength ** 2)))
        line(core, self.CORE_COLOR)
        return pygame.transform.rotozoom(image, angle, 1 / scale)

    def update(self):
        self.pos += self.direction * self.SPEED

        # Zap against the edge of the window
        width, height = pygame.display.get_surface().get_size()
        x = pygame.math.clamp(self.pos.x, 0, width)
        y = pygame.math.clamp(self.pos.y, 0, height)
        if (x, y) != (self.pos.x, self.pos.y):
            self.sprites.remove(self)
            self.sprites.append(Zap(self.sprites, x, y))

    def draw(self, screen):
        center = self.pos - self.direction * (self.LENGTH / 2)
        screen.blit(self.image, self.image.get_rect(center=center))


class Zap:
    """The short burst left where a bullet hits; removes itself when done."""
    UPDATES_PER_FRAME = 5

    def __init__(self, sprites, x, y):
        self.sprites = sprites
        self.pos = (x, y)
        self.frames = [make_pixel_art(rows) for rows in ZAP_ART]
        self.age = 0        # in updates

    def update(self):
        self.age += 1
        if self.age >= self.UPDATES_PER_FRAME * len(self.frames):
            self.sprites.remove(self)

    def draw(self, screen):
        frame = self.frames[self.age // self.UPDATES_PER_FRAME]
        screen.blit(frame, frame.get_rect(center=self.pos))


def main():
    pygame.init()

    screen = pygame.display.set_mode((800, 600))
    pygame.display.set_caption("Monster Shooter")
    clock = pygame.time.Clock()
    sprites = []    # drawn in order, so later sprites appear on top
    sprites.append(Player(sprites))

    running = True
    while running:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                running = False

        # Loop over a copy, since updates can add and remove sprites
        for sprite in list(sprites):
            sprite.update()

        screen.fill(GROUND_COLOR)
        for sprite in sprites:
            sprite.draw(screen)
        pygame.display.flip()
        clock.tick(FPS)

    pygame.quit()

main()