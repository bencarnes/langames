"""
monster_shooter.py - a top-down shooter for everyone on the LAN.
Requires pygame-ce:  pip install pygame-ce

Everyone on the LAN who runs this shows up in the same arena.

    python monster_shooter.py --name alice

Controls
    Up / Down or W / S      walk forward / back
    Left / Right or A / D   turn   (hold Shift to sidestep)
    Space                   shoot  (hold for automatic fire)
    Esc                     quit

Networking model (built on lan_peers.py, stdlib only):
  * Each player is authoritative for its own soldier and broadcasts its
    position every update. Everyone else just draws a copy.
  * A shot is broadcast once, when it's fired. Bullets fly the same way
    everywhere, so every peer simulates its own copy.
"""

import argparse
import getpass
import math
import os
import random

import pygame

from lan_peers import LanNode

APP_ID = "monster-shooter-lan-v1"

FPS = 60
NAME_COLOR = (235, 230, 215)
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


class Soldier:
    """What the local player and the other players have in common."""
    FRAME_SIZE = 96         # each frame of the spritesheet is 96x96
    FRAME_COUNT = 8

    def __init__(self, sprites, x=0, y=0):
        self.sprites = sprites      # the game's sprites; shots are added here
        self.x = x
        self.y = y
        self.angle = 0      # degrees, counterclockwise; 0 faces right

        # Needs the display to exist, so create soldiers after set_mode()
        sheet = pygame.image.load(SOLDIER_SHEET).convert_alpha()
        size = self.FRAME_SIZE
        self.frames = [sheet.subsurface((i * size, 0, size, size))
                       for i in range(self.FRAME_COUNT)]
        self.anim = 0.0     # position in the walk cycle, in frames

    def add_bullet(self, x, y, angle):
        # Goes first, so it's drawn under the gun and slides out of the barrel
        self.sprites.insert(0, Bullet(self.sprites, x, y, angle))

    def draw(self, screen):
        frame = self.frames[int(self.anim) % self.FRAME_COUNT]
        image = pygame.transform.rotate(frame, self.angle)
        # Rotating changes the image size, so re-center it on the soldier
        screen.blit(image, image.get_rect(center=(self.x, self.y)))


class Player(Soldier):
    """The soldier controlled by this computer's keyboard."""
    PIXELS_PER_FRAME = 10   # distance walked per animation frame
    RADIUS = 28             # keeps the body inside the window
    MUZZLE = (45, 9)        # tip of the gun: forward, right of center
    FIRE_INTERVAL = 9       # updates between shots while space is held

    def __init__(self, sprites, node):
        # Start somewhere random, so players don't appear on top of each other
        width, height = pygame.display.get_surface().get_size()
        super().__init__(sprites,
                         random.randint(self.RADIUS, width - self.RADIUS),
                         random.randint(self.RADIUS, height - self.RADIUS))
        self.node = node    # tells the other players what we do
        self.speed = 5      # pixels per update
        self.turn_speed = 4 # degrees per update
        self.cooldown = 0   # updates until automatic fire shoots again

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

        # Each press shoots right away; holding space keeps shooting
        self.cooldown = max(0, self.cooldown - 1)
        pressed = pygame.key.get_just_pressed()[pygame.K_SPACE]
        if pressed or (keys[pygame.K_SPACE] and self.cooldown == 0):
            self.shoot()
            self.cooldown = self.FIRE_INTERVAL

        self.node.broadcast({"t": "state", "x": self.x, "y": self.y,
                             "angle": self.angle, "anim": self.anim})

    def shoot(self):
        muzzle = pygame.Vector2(self.MUZZLE).rotate(-self.angle)
        x, y = self.x + muzzle.x, self.y + muzzle.y
        self.add_bullet(x, y, self.angle)
        self.node.broadcast({"t": "shot", "x": x, "y": y, "angle": self.angle})


class RemotePlayer(Soldier):
    """Another player's soldier, moved by the messages they send."""
    NAME_OFFSET = 52        # how far above the soldier the name goes

    def __init__(self, sprites, name):
        super().__init__(sprites)
        font = pygame.font.SysFont("consolas", 14, bold=True)
        self.label = font.render(name, True, NAME_COLOR)

    def handle_message(self, data):
        kind = data.get("t")
        if kind == "state":
            self.x, self.y = data["x"], data["y"]
            self.angle, self.anim = data["angle"], data["anim"]
            # Not shown until now, because we didn't know where they were
            if self not in self.sprites:
                self.sprites.append(self)
        elif kind == "shot":
            self.add_bullet(data["x"], data["y"], data["angle"])

    def leave(self):
        if self in self.sprites:
            self.sprites.remove(self)

    def update(self):
        pass    # handle_message() does the moving

    def draw(self, screen):
        super().draw(screen)
        center = (self.x, self.y - self.NAME_OFFSET)
        screen.blit(self.label, self.label.get_rect(center=center))


class RemotePlayers:
    """Adds, updates and removes the other players as network events arrive."""

    def __init__(self, sprites, node):
        self.sprites = sprites
        self.node = node
        self.players = {}   # peer id -> RemotePlayer

    def handle_network(self):
        for event in self.node.poll():
            peer = event.peer
            if event.kind == "joined":
                self.players[peer.id] = RemotePlayer(self.sprites, peer.name)
            elif peer.id not in self.players:
                continue    # a late message from someone who already left
            elif event.kind == "left":
                self.players.pop(peer.id).leave()
            elif event.kind == "message":
                self.players[peer.id].handle_message(event.data or {})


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
    parser = argparse.ArgumentParser(description="LAN Monster Shooter (pygame-ce)")
    try:
        default_name = getpass.getuser()
    except Exception:
        default_name = f"player-{random.randint(100, 999)}"
    parser.add_argument("--name", default=default_name)
    args = parser.parse_args()

    pygame.init()

    screen = pygame.display.set_mode((800, 600))
    pygame.display.set_caption(f"Monster Shooter - {args.name}")
    clock = pygame.time.Clock()

    node = LanNode(args.name, app_id=APP_ID).start()
    sprites = []    # drawn in order, so later sprites appear on top
    sprites.append(Player(sprites, node))
    remote_players = RemotePlayers(sprites, node)

    try:
        running = True
        while running:
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    running = False
                elif event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                    running = False

            remote_players.handle_network()

            # Loop over a copy, since updates can add and remove sprites
            for sprite in list(sprites):
                sprite.update()

            screen.fill(GROUND_COLOR)
            for sprite in sprites:
                sprite.draw(screen)
            pygame.display.flip()
            clock.tick(FPS)
    finally:
        node.stop()     # tells the other players we left
        pygame.quit()


if __name__ == "__main__":
    main()
