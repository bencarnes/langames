"""
monster_shooter.py - a top-down shooter for everyone on the LAN.
Requires pygame-ce:  pip install pygame-ce

Everyone on the LAN who runs this shows up in the same arena, and fights the
monsters that wander in.

    python monster_shooter.py --name alice

Controls
    Up / Down or W / S      walk forward / back
    Left / Right or A / D   turn   (hold Shift to sidestep)
    Space                   shoot  (hold for automatic fire)
    Esc                     quit

Networking model (built on lan_peers.py, stdlib only):
  * Each player is authoritative for its own soldier and broadcasts its
    position and health every update. Everyone else just draws a copy.
  * A shot is broadcast once, when it's fired. Bullets fly the same way
    everywhere, so every peer simulates its own copy. Players can shoot each
    other: whoever is hit takes off their own health.
  * The peer that has been running longest is the host. It spawns and moves
    the monsters and decides when they're hurt, and broadcasts the results.
    When a monster bites, the host tells the bitten player, who loses health.
    Everyone keeps a copy, so the next-oldest peer takes over if it leaves.
"""

import argparse
import getpass
import math
import os
import random
import time

import pygame

from lan_peers import LanNode

# Change this whenever older copies of the game wouldn't work with this one, so
# that they ignore each other
APP_ID = "monster-shooter-lan-v3"

FPS = 60
# Has to be the same for everyone, and match the image from make_ground.py
ARENA_SIZE = (1536, 864)
NAME_COLOR = (235, 230, 215)
BAR_BACK = (30, 27, 24)
BAR_GOOD = (104, 134, 74)
BAR_LOW = (164, 62, 44)
GROUND_IMAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "assets", "ground.png")
DIRT_COLOR = (82, 80, 79)       # about the average color of the ground
SHIP_IMAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "assets", "spaceship.png")
SOLDIER_SHEET = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "assets", "soldier_walk.png")
BLOB_SHEET = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "assets", "monster.png")
CRAB_SHEET = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "assets", "crab.png")
SQUIGGLE_SHEET = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                              "assets", "squiggle.png")
BIGFOOT_SHEET = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "assets", "bigfoot.png")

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


def push_out(pos, radius, other_pos, other_radius):
    """How far to move a circle at pos so it stops overlapping the other one."""
    apart = pygame.Vector2(pos) - other_pos
    overlap = radius + other_radius - apart.length()
    if overlap <= 0:
        return pygame.Vector2()
    if not apart:       # exactly on top of each other, so any way out will do
        apart = pygame.Vector2(1, 0).rotate(random.uniform(0, 360))
    return apart.normalize() * overlap


def is_solid(sprite):
    """Whether it blocks the way: living players and monsters do."""
    return isinstance(sprite, (Soldier, Monster)) and sprite.is_alive()


class Ship:
    """The crashed spaceship in the middle of the arena.

    Its body blocks players, monsters and bullets. That's a line with a
    thickness: every point within RADIUS of the line from TAIL to NOSE. The
    wings and debris lie flat, so everyone can walk over them.
    """
    ANGLE = -18             # degrees, counterclockwise; 0 faces right
    CENTER = pygame.Vector2(ARENA_SIZE) / 2
    TAIL = CENTER + pygame.Vector2(-128, 0).rotate(-ANGLE)
    NOSE = CENTER + pygame.Vector2(116, 0).rotate(-ANGLE)
    RADIUS = 44

    def __init__(self):
        image = pygame.image.load(SHIP_IMAGE).convert_alpha()
        self.image = pygame.transform.rotate(image, self.ANGLE)

    @classmethod
    def nearest(cls, pos):
        """The closest point to pos on the line down the middle of the body."""
        line = cls.NOSE - cls.TAIL
        along = (pygame.Vector2(pos) - cls.TAIL).dot(line) / line.length_squared()
        return cls.TAIL + line * pygame.math.clamp(along, 0, 1)

    @classmethod
    def push_out(cls, pos, radius):
        return push_out(pos, radius, cls.nearest(pos), cls.RADIUS)

    @classmethod
    def touches(cls, pos):
        return cls.nearest(pos).distance_to(pos) < cls.RADIUS

    @classmethod
    def way_around(cls, pos, to_target):
        """Which way to walk: to_target, or along the ship if it's in the way."""
        steps = math.ceil(to_target.length() / 20)
        if not any(cls.touches(pos + to_target * (i / steps))
                   for i in range(1, steps)):
            return to_target
        # Go around whichever side the target is closer to
        from_center = pos - cls.CENTER
        side = 90 if from_center.cross(pos + to_target - cls.CENTER) > 0 else -90
        along = (pos - cls.nearest(pos)).rotate(side)
        if not along:
            return to_target
        along.scale_to_length(to_target.length())
        return along

    def update(self):
        pass

    def draw(self, screen):
        screen.blit(self.image, self.image.get_rect(center=self.CENTER))


class Soldier:
    """What the local player and the other players have in common."""
    FRAME_SIZE = 96         # each frame of the spritesheet is 96x96
    FRAME_COUNT = 8         # in the walk cycle; the fallen frame comes after
    HEALTH = 100
    HIT_RADIUS = 22         # how close a bullet has to come to hit
    BODY_RADIUS = 24        # keeps players and monsters from overlapping
    HURT_UPDATES = 8        # how long a hurt soldier flashes red
    BAR_SIZE = (40, 5)
    BAR_OFFSET = 40         # how far above the soldier the health bar goes

    def __init__(self, sprites, x=0, y=0):
        self.sprites = sprites      # the game's sprites; shots are added here
        self.x = x
        self.y = y
        self.angle = 0      # degrees, counterclockwise; 0 faces right

        # Needs the display to exist, so create soldiers after set_mode()
        sheet = pygame.image.load(SOLDIER_SHEET).convert_alpha()
        size = self.FRAME_SIZE
        self.frames = [sheet.subsurface((i * size, 0, size, size))
                       for i in range(self.FRAME_COUNT + 1)]
        self.anim = 0.0     # position in the walk cycle, in frames
        self.health = self.HEALTH
        self.hurt = 0       # updates left to flash red

    def get_pos(self):
        return pygame.Vector2(self.x, self.y)

    def is_alive(self):
        return self.health > 0

    def set_health(self, health):
        if health < self.health:
            self.hurt = self.HURT_UPDATES
        self.health = max(0, health)

    def update(self):
        self.hurt = max(0, self.hurt - 1)

    def add_bullet(self, x, y, angle):
        # Goes just below the soldier, so it slides out from under the gun
        self.sprites.insert(self.sprites.index(self),
                            Bullet(self.sprites, x, y, angle, self))

    def draw(self, screen):
        if self.is_alive():
            frame = self.frames[int(self.anim) % self.FRAME_COUNT]
        else:
            frame = self.frames[self.FRAME_COUNT]
        image = pygame.transform.rotate(frame, self.angle)
        if self.hurt:
            image.fill((90, 0, 0), special_flags=pygame.BLEND_RGB_ADD)
        # Rotating changes the image size, so re-center it on the soldier
        screen.blit(image, image.get_rect(center=(self.x, self.y)))
        if self.is_alive():
            self.draw_health_bar(screen)

    def draw_health_bar(self, screen):
        bar = pygame.Rect((0, 0), self.BAR_SIZE)
        # Stays in the window even when the soldier is at the top
        bar.center = (self.x, max(self.y - self.BAR_OFFSET, self.BAR_SIZE[1]))
        pygame.draw.rect(screen, BAR_BACK, bar.inflate(2, 2))
        fraction = self.health / self.HEALTH
        bar.width = max(1, round(bar.width * fraction))
        pygame.draw.rect(screen, BAR_GOOD if fraction > 0.35 else BAR_LOW, bar)


class Player(Soldier):
    """The soldier controlled by this computer's keyboard."""
    PIXELS_PER_FRAME = 10   # distance walked per animation frame
    RADIUS = 28             # keeps the body inside the window
    MUZZLE = (45, 9)        # tip of the gun: forward, right of center
    FIRE_INTERVAL = 9       # updates between shots while space is held
    RESPAWN_UPDATES = 180   # how long to stay dead

    def __init__(self, sprites, node):
        super().__init__(sprites)
        self.x, self.y = self.find_start()
        self.node = node    # tells the other players what we do
        self.speed = 5      # pixels per update
        self.turn_speed = 4 # degrees per update
        self.cooldown = 0   # updates until automatic fire shoots again
        self.respawn_wait = 0   # updates until we come back to life
        self.font = pygame.font.SysFont("consolas", 22, bold=True)

    def find_start(self):
        """Pick a random spot, away from the other players and the monsters."""
        width, height = pygame.display.get_surface().get_size()
        others = [(s.x, s.y) for s in self.sprites
                  if isinstance(s, Soldier) and s is not self]
        others += [s.pos for s in self.sprites
                   if isinstance(s, Monster) and s.is_alive()]
        spots = [(random.randint(self.RADIUS, width - self.RADIUS),
                  random.randint(self.RADIUS, height - self.RADIUS))
                 for _ in range(20)]
        return max(spots, key=lambda spot: min(
            (math.dist(spot, other) for other in others), default=0))

    def take_damage(self, damage):
        if self.is_alive():
            self.set_health(self.health - damage)
            if not self.is_alive():
                self.respawn_wait = self.RESPAWN_UPDATES

    def hit(self, bullet):
        self.take_damage(bullet.PLAYER_DAMAGE)

    def respawn(self):
        self.x, self.y = self.find_start()
        self.health = self.HEALTH
        self.anim = 0.0
        self.cooldown = 0

    def update(self):
        super().update()
        if self.is_alive():
            self.handle_keys()
        else:
            self.respawn_wait -= 1
            if self.respawn_wait <= 0:
                self.respawn()

        self.node.broadcast({"t": "state", "x": self.x, "y": self.y,
                             "angle": self.angle, "anim": self.anim,
                             "health": self.health})

    def handle_keys(self):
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
        self.x += move.x
        self.y += move.y
        self.stay_clear()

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

    def stay_clear(self):
        """Move out of walls, the ship, monsters and other players."""
        width, height = pygame.display.get_surface().get_size()
        for _ in range(3):      # getting out of one can push us into another
            for other in self.sprites:
                if other is self or not is_solid(other):
                    continue
                push = push_out((self.x, self.y), self.BODY_RADIUS,
                                other.get_pos(), other.BODY_RADIUS)
                self.x += push.x
                self.y += push.y
            push = Ship.push_out((self.x, self.y), self.BODY_RADIUS)
            self.x += push.x
            self.y += push.y
            self.x = pygame.math.clamp(self.x, self.RADIUS, width - self.RADIUS)
            self.y = pygame.math.clamp(self.y, self.RADIUS, height - self.RADIUS)

    def shoot(self):
        muzzle = pygame.Vector2(self.MUZZLE).rotate(-self.angle)
        x, y = self.x + muzzle.x, self.y + muzzle.y
        self.add_bullet(x, y, self.angle)
        self.node.broadcast({"t": "shot", "x": x, "y": y, "angle": self.angle})

    def draw(self, screen):
        super().draw(screen)
        if not self.is_alive():
            seconds = math.ceil(self.respawn_wait / FPS)
            text = self.font.render(f"You died! Back in {seconds}...", True, NAME_COLOR)
            screen.blit(text, text.get_rect(center=screen.get_rect().center))


class RemotePlayer(Soldier):
    """Another player's soldier, moved by the messages they send."""
    NAME_OFFSET = 52        # how far above the soldier the name goes

    def __init__(self, sprites, node, peer):
        super().__init__(sprites)
        self.node = node
        self.peer_id = peer.id
        font = pygame.font.SysFont("consolas", 14, bold=True)
        self.label = font.render(peer.name, True, NAME_COLOR)

    def handle_message(self, data):
        kind = data.get("t")
        if kind == "state":
            self.x, self.y = data["x"], data["y"]
            self.angle, self.anim = data["angle"], data["anim"]
            self.set_health(data["health"])
            # Not shown until now, because we didn't know where they were
            if self not in self.sprites:
                self.sprites.append(self)
        elif kind == "shot" and self in self.sprites:
            self.add_bullet(data["x"], data["y"], data["angle"])

    def hit(self, bullet):
        pass    # their own computer sees the hit too, and takes off the health

    def take_damage(self, damage):
        # Their health is theirs to change; we'll see it in their next state
        self.node.send(self.peer_id, {"t": "bite", "damage": damage})

    def leave(self):
        if self in self.sprites:
            self.sprites.remove(self)

    def draw(self, screen):
        super().draw(screen)
        center = (self.x, self.y - self.NAME_OFFSET)
        screen.blit(self.label, self.label.get_rect(center=center))


class Session:
    """Passes network events on to the other players' soldiers and the monsters."""

    def __init__(self, sprites, node, player, monsters):
        self.sprites = sprites
        self.node = node
        self.player = player
        self.monsters = monsters
        self.players = {}   # peer id -> RemotePlayer

    def handle_network(self):
        for event in self.node.poll():
            peer = event.peer
            if event.kind == "joined":
                self.players[peer.id] = RemotePlayer(self.sprites, self.node, peer)
            elif peer.id not in self.players:
                continue    # a late message from someone who already left
            elif event.kind == "left":
                self.players.pop(peer.id).leave()
                self.monsters.peer_left(peer.id)
            elif event.kind == "message":
                data = event.data or {}
                self.players[peer.id].handle_message(data)
                self.monsters.handle_message(peer.id, data)
                if data.get("t") == "bite":
                    self.player.take_damage(data["damage"])


class Monster:
    """Chases and bites the nearest player until it's shot dead, then lies there.

    Only the host's copy thinks for itself; the others follow the host's
    messages. This is what every kind of monster has in common. Each kind is a
    subclass with its own spritesheet, all with their frames in the same order.
    """
    KIND = None             # names the kind in network messages
    SHEET = None
    WALK_FRAMES = 8         # then one hurt frame, two dying, and the remains
    HURT_FRAME = 8
    DYING_FRAME = 9
    REMAINS_FRAME = 11
    WINDUP_FRAME = 12
    BITE_FRAME = 13
    HEALTH = 6              # each bullet takes away Bullet.DAMAGE
    SPEED = 2               # pixels per update
    TURN_SPEED = 6          # degrees per update
    PIXELS_PER_FRAME = 6    # distance walked per animation frame
    HIT_RADIUS = 22         # how close a bullet has to come to hit
    BODY_RADIUS = 26        # keeps players and monsters from overlapping
    # REACH has to be more than both body radiuses, or it never gets to attack
    REACH = 52              # stops this far from a player, and attacks
    BITE_REACH = 62         # the bite misses a player who gets farther away
    BITE_DAMAGE = 10
    WINDUP_UPDATES = 18     # rears back this long, then bites
    BITE_UPDATES = 10       # how long the bite frame shows
    ATTACK_UPDATES = 48     # from the start of one attack to the next
    SPAWN_WEIGHT = 3        # how common it is, compared to the other kinds
    SPAWN_MARGIN = 50       # how far outside the window it starts
    HURT_UPDATES = 6        # how long the hurt frame shows
    DYING_UPDATES = 8       # how long each dying frame shows

    def __init__(self, monsters, monster_id, x, y):
        self.monsters = monsters
        self.sprites = monsters.sprites
        self.id = monster_id
        self.pos = pygame.Vector2(x, y)
        self.angle = 0      # degrees, counterclockwise; 0 faces right
        self.health = self.HEALTH
        self.anim = 0.0     # position in the walk cycle, in frames
        self.dying = 0      # updates since it died
        self.hurt = 0       # updates left to show the hurt frame
        self.attack = 0     # updates since the attack began, or 0 if not attacking
        self.image = None   # the rotated frame, kept until it changes
        self.image_key = None

    def get_pos(self):
        return self.pos

    def is_alive(self):
        return self.health > 0

    def is_remains(self):
        return self.dying >= 2 * self.DYING_UPDATES

    def hit(self, bullet):
        self.hurt = self.HURT_UPDATES
        if self.monsters.is_host():
            self.set_health(self.health - bullet.DAMAGE)

    def set_health(self, health):
        was_alive = self.is_alive()
        self.health = max(0, health)
        if was_alive and not self.is_alive():
            # Everything else is drawn on top of the dead
            self.sprites.remove(self)
            self.sprites.insert(0, self)

    def update(self):
        self.hurt = max(0, self.hurt - 1)
        if not self.monsters.is_host():
            return
        if self.is_alive():
            self.hunt()
            self.stay_clear()
        elif not self.is_remains():
            self.dying += 1

    def hunt(self):
        soldiers = [s for s in self.sprites
                    if isinstance(s, Soldier) and s.is_alive()]
        target = min(soldiers, default=None,
                     key=lambda s: self.pos.distance_to((s.x, s.y)))
        if target:
            to_target = pygame.Vector2(target.x, target.y) - self.pos
            if to_target.length() > self.REACH:
                to_target = Ship.way_around(self.pos, to_target)
            self.turn_toward(to_target)
            if not self.attack:
                if to_target.length() > self.REACH:
                    self.walk(to_target)
                    return
        elif not self.attack:
            return

        # Attacks run their course, so players can dodge during the windup
        self.attack += 1
        if self.attack == self.WINDUP_UPDATES:
            self.strike(soldiers, target)
        elif self.attack >= self.ATTACK_UPDATES:
            self.attack = 0

    def stay_clear(self):
        """Move out of other monsters, players and the ship."""
        for other in self.monsters.monsters.values():
            if other is not self and other.is_alive():
                push = push_out(self.pos, self.BODY_RADIUS, other.pos, other.BODY_RADIUS)
                # Both give way, but the smaller one more
                mine, theirs = self.BODY_RADIUS ** 2, other.BODY_RADIUS ** 2
                self.pos += push * (theirs / (mine + theirs))
                other.pos -= push * (mine / (mine + theirs))
        # Players last, since they matter most. Only their own computer can
        # move them, so the monster is the one to give way
        for other in self.sprites:
            if isinstance(other, Soldier) and other.is_alive():
                self.pos += push_out(self.pos, self.BODY_RADIUS,
                                     other.get_pos(), other.BODY_RADIUS)
        # Except that nothing moves the ship
        self.pos += Ship.push_out(self.pos, self.BODY_RADIUS)

    def strike(self, soldiers, target):
        if target and self.pos.distance_to((target.x, target.y)) <= self.BITE_REACH:
            target.take_damage(self.BITE_DAMAGE)

    def turn_toward(self, direction):
        if direction:
            heading = math.degrees(math.atan2(-direction.y, direction.x))
            turn = (heading - self.angle + 180) % 360 - 180     # the short way
            turn = pygame.math.clamp(turn, -self.TURN_SPEED, self.TURN_SPEED)
            self.angle = (self.angle + turn) % 360

    def walk(self, to_target):
        # Head for the player, but lean away from monsters that are too close
        move = self.choose_direction(to_target)
        for other in self.monsters.monsters.values():
            away = self.pos - other.pos
            room = self.HIT_RADIUS + other.HIT_RADIUS
            if other is not self and other.is_alive() and 0 < away.length() < room:
                move += away.normalize() * (1 - away.length() / room)
        if move.length() > 1:
            move.normalize_ip()
        move *= self.SPEED
        self.pos += move
        self.anim = (self.anim + move.length() / self.PIXELS_PER_FRAME) % self.WALK_FRAMES

    def choose_direction(self, to_target):
        return to_target.normalize()

    def to_message(self):
        return [self.KIND, self.id, round(self.pos.x, 1), round(self.pos.y, 1),
                round(self.angle, 1), self.health, round(self.anim, 2), self.dying,
                self.attack]

    def follow_message(self, message):
        (_, _, x, y, self.angle, health, self.anim, self.dying,
         self.attack) = message
        self.pos.update(x, y)
        self.set_health(health)

    def draw(self, screen):
        if self.is_remains():
            index = self.REMAINS_FRAME
        elif not self.is_alive():
            index = self.DYING_FRAME + self.dying // self.DYING_UPDATES
        # Attacks show even while it's being shot, so players can see them coming
        elif 0 < self.attack < self.WINDUP_UPDATES:
            index = self.WINDUP_FRAME
        elif 0 < self.attack < self.WINDUP_UPDATES + self.BITE_UPDATES:
            index = self.BITE_FRAME
        elif self.hurt:
            index = self.HURT_FRAME
        else:
            index = int(self.anim) % self.WALK_FRAMES
        # Remains never change, so there's no need to rotate them every time
        if self.image_key != (index, self.angle):
            self.image_key = (index, self.angle)
            self.image = pygame.transform.rotate(self.monsters.frames[self.KIND][index],
                                                 self.angle)
        screen.blit(self.image, self.image.get_rect(center=self.pos))


class Blob(Monster):
    """A one-eyed blob that plods straight at you."""
    KIND = "blob"
    SHEET = BLOB_SHEET


class Crab(Monster):
    """A quick, fragile crab that scuttles from side to side as it closes in."""
    KIND = "crab"
    SHEET = CRAB_SHEET
    HEALTH = 4
    SPEED = 3
    HIT_RADIUS = 24
    BODY_RADIUS = 30
    REACH = 56
    BITE_REACH = 66
    SCUTTLE_ANGLE = 50      # how far off a straight line it moves, in degrees
    SCUTTLE_UPDATES = (25, 60)  # shortest and longest run to one side
    CHARGE_DISTANCE = 110   # this close, it comes straight at you

    def __init__(self, monsters, monster_id, x, y):
        super().__init__(monsters, monster_id, x, y)
        self.side = random.choice((-1, 1))
        self.scuttle_wait = random.randint(*self.SCUTTLE_UPDATES)

    def choose_direction(self, to_target):
        direction = super().choose_direction(to_target)
        if to_target.length() <= self.CHARGE_DISTANCE:
            return direction
        self.scuttle_wait -= 1
        if self.scuttle_wait <= 0:
            self.side = -self.side
            self.scuttle_wait = random.randint(*self.SCUTTLE_UPDATES)
        return direction.rotate(self.side * self.SCUTTLE_ANGLE)


class Squiggle(Monster):
    """A little one-eyed snake: fast and hard to hit, but weak."""
    KIND = "squiggle"
    SHEET = SQUIGGLE_SHEET
    HEALTH = 2
    SPEED = 3.5
    PIXELS_PER_FRAME = 5
    HIT_RADIUS = 16
    BODY_RADIUS = 18
    REACH = 44
    BITE_REACH = 54
    BITE_DAMAGE = 5
    WEAVE_ANGLE = 40        # how far it swerves to each side, in degrees
    WEAVE_UPDATES = 50      # how long a swerve left and right takes

    def __init__(self, monsters, monster_id, x, y):
        super().__init__(monsters, monster_id, x, y)
        self.weave = random.randrange(self.WEAVE_UPDATES)

    def choose_direction(self, to_target):
        self.weave = (self.weave + 1) % self.WEAVE_UPDATES
        swerve = math.sin(2 * math.pi * self.weave / self.WEAVE_UPDATES)
        return super().choose_direction(to_target).rotate(swerve * self.WEAVE_ANGLE)


class Bigfoot(Monster):
    """A huge, slow sasquatch that pounds the ground with both fists.

    The pound hurts everyone under or in front of it, not just its target.
    """
    KIND = "bigfoot"
    SHEET = BIGFOOT_SHEET
    HEALTH = 30
    SPEED = 1.5
    TURN_SPEED = 3
    PIXELS_PER_FRAME = 10
    HIT_RADIUS = 60
    BODY_RADIUS = 72
    HURT_UPDATES = 3        # barely flinches
    DYING_UPDATES = 14
    REACH = 98
    POUND_REACH = 85        # how far in front the fists land
    POUND_RADIUS = 45       # how close to them it hurts
    BITE_DAMAGE = 30
    WINDUP_UPDATES = 36
    BITE_UPDATES = 18
    ATTACK_UPDATES = 90
    SPAWN_WEIGHT = 1
    SPAWN_MARGIN = 130

    def strike(self, soldiers, target):
        forward = pygame.Vector2(1, 0).rotate(-self.angle)
        for soldier in soldiers:
            offset = pygame.Vector2(soldier.x, soldier.y) - self.pos
            ahead = pygame.math.clamp(offset.dot(forward), 0, self.POUND_REACH)
            if offset.distance_to(forward * ahead) <= self.POUND_RADIUS:
                soldier.take_damage(self.BITE_DAMAGE)


class Monsters:
    """Runs the monsters if we're the host, or copies them from the host.

    Lives in the sprite list to get its updates, but has nothing to draw.
    """
    KINDS = {kind.KIND: kind for kind in (Blob, Crab, Squiggle, Bigfoot)}
    SPAWN_INTERVAL = 180    # updates between new monsters
    MAX_ALIVE = 6
    RANK_INTERVAL = 60      # updates between telling peers how old we are
    REMAINS_PER_MESSAGE = 8
    REMAINS_FADE = 0.55     # how far their colors shift to the dirt's, 0 to 1
    REMAINS_ALPHA = 190     # out of 255

    def __init__(self, sprites, node):
        self.sprites = sprites
        self.node = node
        self.monsters = {}  # monster id -> Monster
        self.ranks = {node.id: [time.time(), node.id]}  # the lowest is host
        self.following = node.id    # the host our monsters came from
        self.age = 0        # in updates
        # Starting with a wait also gives us time to find an older game
        self.spawn_wait = self.SPAWN_INTERVAL
        self.spawned = 0
        self.next_remains = 0

        self.frames = {name: self.load_frames(kind.SHEET)
                       for name, kind in self.KINDS.items()}

    def load_frames(self, path):
        sheet = pygame.image.load(path).convert_alpha()
        size = sheet.get_height()   # frames are square
        frames = [sheet.subsurface((x, 0, size, size))
                  for x in range(0, sheet.get_width(), size)]
        self.fade_into_ground(frames[Monster.REMAINS_FRAME])
        return frames

    def fade_into_ground(self, image):
        """Dull the remains, so live monsters stand out when they walk over."""
        keep = 1 - self.REMAINS_FADE
        dirt = [round(part * self.REMAINS_FADE) for part in DIRT_COLOR]
        image.fill([round(255 * keep)] * 3, special_flags=pygame.BLEND_RGB_MULT)
        image.fill(dirt, special_flags=pygame.BLEND_RGB_ADD)
        # Let some of the ground's texture show through, too
        image.fill((255, 255, 255, self.REMAINS_ALPHA),
                   special_flags=pygame.BLEND_RGBA_MULT)

    def host_id(self):
        return min(self.ranks.values())[1]

    def is_host(self):
        return self.host_id() == self.node.id

    def update(self):
        if self.age % self.RANK_INTERVAL == 0:
            self.node.broadcast({"t": "rank", "rank": self.ranks[self.node.id]})
        self.age += 1

        if self.is_host():
            self.following = self.node.id
            alive = sum(m.is_alive() for m in self.monsters.values())
            self.spawn_wait = max(0, self.spawn_wait - 1)
            if self.spawn_wait == 0 and alive < self.MAX_ALIVE:
                self.spawn()
                self.spawn_wait = self.SPAWN_INTERVAL
            self.send_monsters()

    def draw(self, screen):
        pass

    def spawn(self):
        width, height = pygame.display.get_surface().get_size()
        kinds = list(self.KINDS.values())
        kind = random.choices(kinds, [k.SPAWN_WEIGHT for k in kinds])[0]
        margin = kind.SPAWN_MARGIN
        x = random.uniform(0, width)
        y = random.uniform(0, height)
        x, y = random.choice([(-margin, y), (width + margin, y),
                              (x, -margin), (x, height + margin)])
        self.spawned += 1
        monster = self.add(kind.KIND, f"{self.node.id[:8]}-{self.spawned}", x, y)
        # Start out facing the middle of the window
        monster.angle = math.degrees(math.atan2(y - height / 2, width / 2 - x)) % 360

    def add(self, kind, monster_id, x, y):
        monster = self.KINDS[kind](self, monster_id, x, y)
        self.monsters[monster_id] = monster
        self.sprites.append(monster)
        return monster

    def clear(self):
        for monster in self.monsters.values():
            self.sprites.remove(monster)
        self.monsters.clear()

    def send_monsters(self):
        # Remains pile up but never change, so send only a few at a time, in
        # rotation. That keeps messages small, and new players still get all.
        active = [m for m in self.monsters.values() if not m.is_remains()]
        remains = [m for m in self.monsters.values() if m.is_remains()]
        if self.next_remains >= len(remains):
            self.next_remains = 0
        end = self.next_remains + self.REMAINS_PER_MESSAGE
        batch = active + remains[self.next_remains:end]
        self.next_remains = end
        self.node.broadcast({"t": "monsters", "rank": self.ranks[self.node.id],
                             "monsters": [m.to_message() for m in batch]})

    def handle_message(self, peer_id, data):
        if "rank" in data:
            self.ranks[peer_id] = data["rank"]
        if data.get("t") != "monsters" or peer_id != self.host_id():
            return

        if self.following != peer_id:
            # If the old host left, the new one carries on with the same
            # monsters. If it's still here, we've met an older game: join that.
            if self.following in self.ranks:
                self.clear()
            self.following = peer_id
        for message in data["monsters"]:
            kind, monster_id, x, y = message[:4]
            monster = (self.monsters.get(monster_id)
                       or self.add(kind, monster_id, x, y))
            monster.follow_message(message)

    def peer_left(self, peer_id):
        self.ranks.pop(peer_id, None)


class Bullet:
    """A phaser bolt: a glowing line with a white-hot core."""
    SPEED = 13              # pixels per update
    DAMAGE = 1              # health taken from a monster
    PLAYER_DAMAGE = 5       # health taken from another player
    LENGTH = 32             # a bit shorter than the soldier's gun
    CORE_RADIUS = 1.5
    GLOW_RADIUS = 9
    GLOW_COLOR = (60, 150, 255)
    CORE_COLOR = (235, 255, 255)

    def __init__(self, sprites, x, y, angle, shooter=None):
        self.sprites = sprites
        self.shooter = shooter      # can't be hit by their own shot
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

        targets = [s for s in self.sprites if is_solid(s)
                   and s is not self.shooter and self.touches(s)]
        if targets:
            # If it reaches several at once, the nearest one stops it
            target = min(targets, key=lambda s: s.get_pos().dot(self.direction))
            target.hit(self)
            self.sprites.remove(self)
            self.sprites.append(Zap(self.sprites, *self.pos))
            return

        if Ship.touches(self.pos):
            self.sprites.remove(self)
            self.sprites.append(Zap(self.sprites, *self.pos))
            return

        # Zap against the edge of the window
        width, height = pygame.display.get_surface().get_size()
        x = pygame.math.clamp(self.pos.x, 0, width)
        y = pygame.math.clamp(self.pos.y, 0, height)
        if (x, y) != (self.pos.x, self.pos.y):
            self.sprites.remove(self)
            self.sprites.append(Zap(self.sprites, x, y))

    def touches(self, target):
        # Measure from the closest point along the bolt, not just its tip
        pos = target.get_pos()
        behind_tip = (self.pos - pos).dot(self.direction)
        behind_tip = pygame.math.clamp(behind_tip, 0, self.LENGTH)
        closest = self.pos - self.direction * behind_tip
        return closest.distance_to(pos) < target.HIT_RADIUS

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

    # Everyone shares the same arena, so scale it to fit whatever screen we have
    screen = pygame.display.set_mode(ARENA_SIZE, pygame.FULLSCREEN | pygame.SCALED)
    pygame.mouse.set_visible(False)
    pygame.display.set_caption(f"Monster Shooter - {args.name}")
    clock = pygame.time.Clock()
    ground = pygame.image.load(GROUND_IMAGE).convert()  # fills the arena

    node = LanNode(args.name, app_id=APP_ID).start()
    sprites = [Ship()]  # drawn in order, so later sprites appear on top
    player = Player(sprites, node)
    sprites.append(player)
    monsters = Monsters(sprites, node)
    sprites.append(monsters)
    session = Session(sprites, node, player, monsters)

    try:
        running = True
        while running:
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    running = False
                elif event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                    running = False

            session.handle_network()

            # Loop over a copy, since updates can add and remove sprites
            for sprite in list(sprites):
                sprite.update()

            screen.blit(ground, (0, 0))
            for sprite in sprites:
                sprite.draw(screen)
            pygame.display.flip()
            clock.tick(FPS)
    finally:
        node.stop()     # tells the other players we left
        pygame.quit()


if __name__ == "__main__":
    main()
