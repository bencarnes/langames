"""
gorillas.py - a real-time, networked take on the 1991 QBasic GORILLAS.BAS.
Requires pygame-ce:  pip install pygame-ce

Everyone on the LAN who runs this joins the same city skyline. There are no
turns: aim and throw bananas whenever you like (short cooldown between throws).

    python gorillas.py --name alice

Controls
    Up / Down      adjust angle   (hold Shift for faster)
    Left / Right   adjust power   (hold Shift for faster)
    Space          throw banana
    Esc            quit

Networking model (built on lan_peers.py, stdlib only):
  * The oldest world on the LAN wins: when instances meet, the one with the
    newer skyline adopts the older one (seed + craters + wind).
  * Each player is authoritative for its own gorilla (position, score) and for
    the bananas it throws. The thrower simulates its banana, decides what it
    hit, and broadcasts the impact. Everyone else just animates a copy.
"""

from __future__ import annotations

import argparse
import getpass
import math
import random
import time

import pygame

from lan_peers import LanNode

APP_ID = "gorillas-lan-v1"

W, H = 1000, 600
FPS = 60
SKY = (0, 0, 170)
BUILDING_COLORS = [(0, 170, 170), (170, 0, 0), (170, 170, 170)]
WINDOW_LIT, WINDOW_DARK = (255, 255, 85), (85, 85, 85)
GORILLA_COLOR = (255, 170, 82)
GORILLA_DARK = (170, 85, 0)
SUN_COLOR = (255, 255, 85)
BANANA_COLOR = (255, 255, 0)
WIND_COLOR = (255, 136, 0)
PLAYER_COLORS = [(255, 85, 85), (85, 255, 85), (255, 255, 85), (255, 85, 255), (85, 255, 255),
                 (255, 255, 255), (255, 170, 0), (170, 170, 255), (255, 153, 204), (153, 255, 153)]

GRAVITY = 400.0           # px/s^2
POWER_SCALE = 7.5         # power 100 -> 750 px/s
WIND_SCALE = 8.0          # wind 1 -> 8 px/s^2 sideways
PHYS_DT = 1 / 120
COOLDOWN = 0.5            # seconds between throws
BANANA_CRATER = 18
GORILLA_CRATER = 40
RESPAWN_DELAY = 1.5
GORILLA_HALF_W, GORILLA_H = 15, 34
SUN_X, SUN_Y, SUN_R = W // 2, 50, 22
STATE_INTERVAL = 0.1
MAX_SYNC_CRATERS = 400


def player_color(pid: str):
    return PLAYER_COLORS[int(pid[:8], 16) % len(PLAYER_COLORS)]


class World:
    """The skyline. Fully determined by `seed`, plus craters carved during play.

    The city is drawn onto a per-pixel-alpha surface; craters are punched out as
    transparent circles, so "is this point solid?" is just an alpha lookup.
    """

    def __init__(self, seed: int, key: tuple[float, str], wind: int | None = None,
                 craters: list | None = None):
        self.seed = seed
        self.key = key                      # (created_time, creator_id); smaller = older = wins
        rng = random.Random(seed)
        self.buildings = []
        self.surface = pygame.Surface((W, H), pygame.SRCALPHA)
        x = 0
        while x < W:
            bw = rng.randint(55, 110)
            if W - (x + bw) < 45:
                bw = W - x
            top = H - rng.randint(120, 400)
            color = rng.choice(BUILDING_COLORS)
            pygame.draw.rect(self.surface, color, (x, top, bw - 1, H - top))
            for wy in range(top + 10, H - 14, 22):
                for wx in range(x + 8, x + bw - 12, 16):
                    lit = rng.random() < 0.7
                    pygame.draw.rect(self.surface, WINDOW_LIT if lit else WINDOW_DARK, (wx, wy, 6, 10))
            self.buildings.append((x, x + bw, top))
            x += bw
        self.wind = wind if wind is not None else rng.randint(-10, 10)
        self.craters: list[list[float]] = []
        for cx, cy, r in craters or []:
            self.carve(cx, cy, r)

    def carve(self, x: float, y: float, r: float) -> None:
        self.craters.append([round(x, 1), round(y, 1), r])
        pygame.draw.circle(self.surface, (0, 0, 0, 0), (int(x), int(y)), int(r))

    def solid(self, x: float, y: float) -> bool:
        if not (0 <= x < W and 0 <= y < H):
            return False
        return self.surface.get_at((int(x), int(y))).a > 0

    def surface_y(self, x: float) -> float:
        for y in range(0, H, 2):
            if self.solid(x, y):
                return y
        return H

    def to_msg(self) -> dict:
        return {"t": "world", "seed": self.seed, "key": list(self.key), "wind": self.wind,
                "craters": self.craters[-MAX_SYNC_CRATERS:]}


class Game:
    def __init__(self, name: str):
        pygame.init()
        self.screen = pygame.display.set_mode((W, H))
        pygame.display.set_caption(f"Gorillas LAN - {name}")
        self.clock = pygame.time.Clock()
        self.font = pygame.font.SysFont("consolas", 15, bold=True)
        self.small = pygame.font.SysFont("consolas", 12)
        self.label_font = pygame.font.SysFont("consolas", 13, bold=True)
        self.big = pygame.font.SysFont("consolas", 22, bold=True)

        self.node = LanNode(name, app_id=APP_ID).start()
        self.my_id = self.node.id
        self.name = name

        self.world = World(random.randrange(1 << 30), (time.time(), self.my_id))
        self.me = {"x": 0.0, "y": 0.0, "b": 0, "score": 0, "deaths": 0, "alive": True,
                   "angle": 45.0, "power": 60.0}
        self.respawn_at = 0.0
        self.last_throw = -999.0
        self.arms_up_until = 0.0
        self.others: dict[str, dict] = {}
        self.bananas: dict[str, dict] = {}
        self.explosions: list[dict] = []
        self.sun_shock_until = 0.0
        self.banana_seq = 0
        self.held_since: dict[int, float] = {}
        self.last_state_sent = 0.0
        self.phys_accum = 0.0
        self.status_msg, self.status_until = "", 0.0
        self.running = True

        self.respawn()

    # ------------------------------------------------------------ lifecycle

    def run(self):
        try:
            while self.running:
                dt = min(self.clock.tick(FPS) / 1000.0, 0.1)
                self.handle_input(dt)
                self.handle_network()

                self.phys_accum += dt
                while self.phys_accum >= PHYS_DT:
                    self.step_bananas(PHYS_DT)
                    self.phys_accum -= PHYS_DT

                now = time.monotonic()
                if not self.me["alive"] and now >= self.respawn_at:
                    self.respawn()
                if now - self.last_state_sent > STATE_INTERVAL:
                    self.send_state()

                self.draw()
                pygame.display.flip()
        finally:
            self.node.stop()
            pygame.quit()

    # --------------------------------------------------------------- input

    AIM_KEYS = (pygame.K_UP, pygame.K_DOWN, pygame.K_LEFT, pygame.K_RIGHT)

    def handle_input(self, dt: float):
        shift = bool(pygame.key.get_mods() & pygame.KMOD_SHIFT)
        for ev in pygame.event.get():
            if ev.type == pygame.QUIT:
                self.running = False
            elif ev.type == pygame.KEYDOWN:
                if ev.key == pygame.K_ESCAPE:
                    self.running = False
                elif ev.key == pygame.K_SPACE:
                    self.throw()
                elif ev.key in self.AIM_KEYS:
                    # Fresh press nudges by one step for fine aiming.
                    self.held_since[ev.key] = time.monotonic()
                    self.adjust(ev.key, 5 if shift else 1)
            elif ev.type == pygame.KEYUP:
                self.held_since.pop(ev.key, None)

        now = time.monotonic()
        rate = 90.0 if shift else 30.0
        for key, since in self.held_since.items():
            if now - since > 0.25:              # continuous change after a short hold
                self.adjust(key, rate * dt)

    def adjust(self, key: int, amount: float):
        m = self.me
        if key == pygame.K_UP:
            m["angle"] = min(180.0, m["angle"] + amount)
        elif key == pygame.K_DOWN:
            m["angle"] = max(0.0, m["angle"] - amount)
        elif key == pygame.K_RIGHT:
            m["power"] = min(100.0, m["power"] + amount)
        elif key == pygame.K_LEFT:
            m["power"] = max(5.0, m["power"] - amount)

    # ------------------------------------------------------------- actions

    def flash(self, text: str, secs: float = 2.5):
        self.status_msg, self.status_until = text, time.monotonic() + secs

    def respawn(self):
        taken = {o["b"] for o in self.others.values() if o.get("alive", True)}
        n = len(self.world.buildings)
        # Keep away from the screen edges and from other gorillas if possible.
        candidates = [i for i in range(1, n - 1) if i not in taken] or list(range(1, n - 1)) or [0]
        i = random.choice(candidates)
        x0, x1, _ = self.world.buildings[i]
        x = (x0 + x1) / 2
        self.me.update(x=x, y=self.world.surface_y(x), b=i, alive=True)
        # Default aim toward the middle of the screen.
        if (x < W / 2 and self.me["angle"] > 90) or (x >= W / 2 and self.me["angle"] < 90):
            self.me["angle"] = 180 - self.me["angle"]
        self.send_state()

    def throw(self):
        now = time.monotonic()
        if not self.me["alive"] or now - self.last_throw < COOLDOWN:
            return
        self.last_throw = now
        self.arms_up_until = now + 0.3
        a = math.radians(self.me["angle"])
        speed = self.me["power"] * POWER_SCALE
        self.banana_seq += 1
        bid = f"{self.my_id}:{self.banana_seq}"
        x, y = self.me["x"], self.me["y"] - GORILLA_H - 4
        vx, vy = math.cos(a) * speed, -math.sin(a) * speed
        self.bananas[bid] = {"owner": self.my_id, "x": x, "y": y, "vx": vx, "vy": vy,
                             "t": 0.0, "hidden": False}
        self.node.broadcast({"t": "throw", "bid": bid, "x": x, "y": y, "vx": vx, "vy": vy})

    def die(self, killer_name: str):
        self.me["alive"] = False
        self.me["deaths"] += 1
        self.respawn_at = time.monotonic() + RESPAWN_DELAY
        self.flash(f"You were splattered by {killer_name}!")
        self.send_state()

    def apply_impact(self, x, y, r, victim):
        self.world.carve(x, y, r)
        self.explosions.append({"x": x, "y": y, "r": r, "t0": time.monotonic(), "big": r > BANANA_CRATER})
        if victim and victim in self.others:
            self.others[victim]["hidden_until"] = time.monotonic() + RESPAWN_DELAY

    def adopt_world(self, msg):
        self.world = World(msg["seed"], tuple(msg["key"]), msg["wind"], msg["craters"])
        self.bananas.clear()
        self.explosions.clear()
        self.respawn()
        self.flash("Joined the city!")

    # ----------------------------------------------------------- networking

    def send_state(self):
        m = self.me
        self.node.broadcast({"t": "state", "x": m["x"], "y": m["y"], "b": m["b"],
                             "score": m["score"], "deaths": m["deaths"], "alive": m["alive"],
                             "wk": list(self.world.key)})
        self.last_state_sent = time.monotonic()

    def handle_network(self):
        for ev in self.node.poll():
            pid = ev.peer.id
            if ev.kind == "joined":
                self.node.send(pid, self.world.to_msg())
                self.flash(f"{ev.peer.name} joined")
                continue
            if ev.kind == "left":
                self.others.pop(pid, None)
                self.flash(f"{ev.peer.name} left")
                continue

            d = ev.data or {}
            t = d.get("t")
            if t == "state":
                o = self.others.setdefault(pid, {"hidden_until": 0.0})
                o.update(name=ev.peer.name, x=d["x"], y=d["y"], b=d["b"], score=d["score"],
                         deaths=d.get("deaths", 0), alive=d["alive"])
                if tuple(d["wk"]) < self.world.key:
                    self.node.send(pid, {"t": "world_req"})
            elif t == "world_req":
                self.node.send(pid, self.world.to_msg())
            elif t == "world":
                if tuple(d["key"]) < self.world.key:
                    self.adopt_world(d)
            elif t == "throw":
                self.bananas[d["bid"]] = {"owner": pid, "x": d["x"], "y": d["y"],
                                          "vx": d["vx"], "vy": d["vy"], "t": 0.0, "hidden": False}
                if pid in self.others:
                    self.others[pid]["arms_up_until"] = time.monotonic() + 0.3
            elif t == "impact":
                self.bananas.pop(d["bid"], None)
                victim = d.get("victim")
                self.apply_impact(d["x"], d["y"], d["r"], victim if victim != self.my_id else None)
                if "wind" in d:
                    self.world.wind = d["wind"]
                if victim == self.my_id and self.me["alive"]:
                    self.die(ev.peer.name)
                elif victim and victim != pid:
                    vname = self.others.get(victim, {}).get("name", "someone")
                    self.flash(f"{ev.peer.name} splattered {vname}!")

    # -------------------------------------------------------------- physics

    def gorillas(self):
        """Yield (id, x, y) for every live, visible gorilla."""
        now = time.monotonic()
        if self.me["alive"]:
            yield self.my_id, self.me["x"], self.me["y"]
        for pid, o in self.others.items():
            if o.get("alive") and now >= o.get("hidden_until", 0):
                yield pid, o["x"], o["y"]

    def step_bananas(self, dt: float):
        accel_x = self.world.wind * WIND_SCALE
        for bid, bn in list(self.bananas.items()):
            if bn["hidden"]:
                bn["t"] += dt
                if bn["t"] > 3:                 # remote impact never arrived
                    del self.bananas[bid]
                continue
            bn["vx"] += accel_x * dt
            bn["vy"] += GRAVITY * dt
            bn["x"] += bn["vx"] * dt
            bn["y"] += bn["vy"] * dt
            bn["t"] += dt
            x, y = bn["x"], bn["y"]

            if (x - SUN_X) ** 2 + (y - SUN_Y) ** 2 < SUN_R ** 2:
                self.sun_shock_until = time.monotonic() + 1.0

            if x < -60 or x > W + 60 or y > H:
                del self.bananas[bid]
                continue

            hit_gorilla = None
            for gid, gx, gy in self.gorillas():
                if gid == bn["owner"] and bn["t"] < 0.25:
                    continue                    # don't hit yourself on release
                if abs(x - gx) <= GORILLA_HALF_W and gy - GORILLA_H <= y <= gy:
                    hit_gorilla = (gid, gx, gy)
                    break

            if bn["owner"] != self.my_id:
                # Remote banana: stop drawing on contact, wait for thrower's verdict.
                if hit_gorilla or self.world.solid(x, y):
                    bn["hidden"], bn["t"] = True, 0.0
                continue

            if hit_gorilla:
                gid, gx, gy = hit_gorilla
                cx, cy = gx, gy - GORILLA_H / 2
                new_wind = random.randint(-10, 10)
                self.world.wind = new_wind
                del self.bananas[bid]
                self.node.broadcast({"t": "impact", "bid": bid, "x": cx, "y": cy,
                                     "r": GORILLA_CRATER, "victim": gid, "wind": new_wind})
                if gid == self.my_id:
                    self.me["score"] -= 1
                    self.apply_impact(cx, cy, GORILLA_CRATER, None)
                    self.die("yourself")
                else:
                    self.me["score"] += 1
                    self.apply_impact(cx, cy, GORILLA_CRATER, gid)
                    self.flash(f"You splattered {self.others[gid]['name']}!")
                    self.send_state()
            elif self.world.solid(x, y):
                del self.bananas[bid]
                self.apply_impact(x, y, BANANA_CRATER, None)
                self.node.broadcast({"t": "impact", "bid": bid, "x": x, "y": y,
                                     "r": BANANA_CRATER, "victim": None})

    # -------------------------------------------------------------- drawing

    def text(self, s, pos, color=(255, 255, 255), font=None, anchor="topleft"):
        img = (font or self.font).render(s, True, color)
        rect = img.get_rect(**{anchor: pos})
        self.screen.blit(img, rect)

    def draw_gorilla(self, x, y, arms_up, label, color, is_me):
        s, g = self.screen, GORILLA_COLOR
        x, y = int(x), int(y)
        pygame.draw.rect(s, g, (x - 10, y - 10, 7, 10))             # legs
        pygame.draw.rect(s, g, (x + 3, y - 10, 7, 10))
        pygame.draw.rect(s, g, (x - 11, y - 25, 22, 17))            # body
        pygame.draw.line(s, GORILLA_DARK, (x - 7, y - 19), (x - 1, y - 17), 2)
        pygame.draw.line(s, GORILLA_DARK, (x + 7, y - 19), (x + 1, y - 17), 2)
        pygame.draw.rect(s, g, (x - 6, y - 34, 12, 9))              # head
        pygame.draw.line(s, (102, 51, 0), (x - 5, y - 31), (x + 5, y - 31), 2)
        if arms_up:
            pygame.draw.rect(s, g, (x - 17, y - 38, 6, 18))
            pygame.draw.rect(s, g, (x + 11, y - 38, 6, 18))
        else:
            pygame.draw.rect(s, g, (x - 17, y - 24, 6, 14))
            pygame.draw.rect(s, g, (x + 11, y - 24, 6, 14))
        if is_me:
            pygame.draw.polygon(s, color, [(x - 5, y - 62), (x + 5, y - 62), (x, y - 56)])
        self.text(label, (x, y - 46), color, self.label_font, "midbottom")

    def draw_sun(self, shocked):
        s, x, y, r = self.screen, SUN_X, SUN_Y, SUN_R
        for i in range(12):
            a = i * math.pi / 6
            pygame.draw.line(s, SUN_COLOR, (x + math.cos(a) * r, y + math.sin(a) * r),
                             (x + math.cos(a) * (r + 10), y + math.sin(a) * (r + 10)), 2)
        pygame.draw.circle(s, SUN_COLOR, (x, y), r)
        pygame.draw.circle(s, (0, 0, 0), (x - 7, y - 5), 3)
        pygame.draw.circle(s, (0, 0, 0), (x + 7, y - 5), 3)
        if shocked:
            pygame.draw.circle(s, (0, 0, 0), (x, y + 8), 5)
        else:
            pygame.draw.arc(s, (0, 0, 0), (x - 11, y - 6, 22, 18), math.radians(200), math.radians(340), 2)

    def draw(self):
        s = self.screen
        now = time.monotonic()
        s.fill(SKY)
        self.draw_sun(now < self.sun_shock_until)
        s.blit(self.world.surface, (0, 0))

        for pid, o in self.others.items():
            if o.get("alive") and now >= o.get("hidden_until", 0):
                self.draw_gorilla(o["x"], o["y"], now < o.get("arms_up_until", 0),
                                  o["name"], player_color(pid), False)

        m = self.me
        if m["alive"]:
            self.draw_gorilla(m["x"], m["y"], now < self.arms_up_until, self.name,
                              player_color(self.my_id), True)
            # Dotted aim indicator, length proportional to power.
            a = math.radians(m["angle"])
            sx, sy = m["x"], m["y"] - GORILLA_H - 4
            length = 15 + m["power"] * 0.8
            for d in range(0, int(length), 7):
                px, py = sx + math.cos(a) * d, sy - math.sin(a) * d
                pygame.draw.circle(s, (255, 255, 255), (int(px), int(py)), 1)
            tip = (sx + math.cos(a) * length, sy - math.sin(a) * length)
            pygame.draw.circle(s, (255, 255, 255), (int(tip[0]), int(tip[1])), 3)

        for bn in self.bananas.values():
            if bn["hidden"]:
                continue
            x, y = int(bn["x"]), int(bn["y"])
            spin = math.radians((bn["t"] * 720) % 360)
            pygame.draw.arc(s, BANANA_COLOR, (x - 6, y - 6, 12, 12), spin, spin + math.radians(200), 3)

        alive = []
        for e in self.explosions:
            age = now - e["t0"]
            dur = 0.6 if e["big"] else 0.35
            if age > dur:
                continue
            alive.append(e)
            k = age / dur
            r = e["r"] * (0.4 + 0.8 * math.sin(k * math.pi))
            col = (255, 85, 85) if k < 0.5 else (255, 170, 0)
            pygame.draw.circle(s, col, (int(e["x"]), int(e["y"])), max(1, int(r)))
        self.explosions = alive

        # HUD: aim + cooldown
        if not m["alive"]:
            ready = "respawning"
        elif now - self.last_throw >= COOLDOWN:
            ready = "READY"
        else:
            ready = "..."
        self.text(f"Angle: {m['angle']:5.1f}   Power: {m['power']:5.1f}   {ready}", (10, 10))
        self.text("Up/Down angle  Left/Right power  (Shift = faster)  Space throw  Esc quit",
                  (10, 30), (170, 170, 170), self.small)

        # Scoreboard
        rows = [(m["score"], self.name, self.my_id, m["deaths"])]
        rows += [(o["score"], o["name"], pid, o.get("deaths", 0))
                 for pid, o in self.others.items() if "score" in o]
        rows.sort(key=lambda r: -r[0])
        for i, (score, name, pid, deaths) in enumerate(rows):
            self.text(f"{name[:14]:<14} {score:>3}  ({deaths} deaths)", (W - 10, 10 + i * 18),
                      player_color(pid), anchor="topright")

        # Wind arrow, bottom centre (as in the original)
        wind = self.world.wind
        x0, y0 = W // 2, H - 12
        pygame.draw.rect(s, (0, 0, 0), (x0 - 70, H - 38, 140, 36))
        if wind:
            x1 = x0 + wind * 6
            pygame.draw.line(s, WIND_COLOR, (x0, y0), (x1, y0), 3)
            sgn = 1 if wind > 0 else -1
            pygame.draw.polygon(s, WIND_COLOR, [(x1 + sgn * 6, y0), (x1, y0 - 5), (x1, y0 + 5)])
        self.text(f"wind {wind:+d}", (x0, H - 22), WIND_COLOR, self.small, "midbottom")

        if now < self.status_until:
            self.text(self.status_msg, (W // 2, 110), font=self.big, anchor="center")
        if not self.others:
            self.text("Waiting for other players on the LAN...", (W // 2, 140),
                      (170, 170, 170), self.small, "center")


def main():
    ap = argparse.ArgumentParser(description="Real-time LAN Gorillas (pygame-ce)")
    try:
        default_name = getpass.getuser()
    except Exception:
        default_name = f"player-{random.randint(100, 999)}"
    ap.add_argument("--name", default=default_name)
    args = ap.parse_args()
    Game(args.name).run()


if __name__ == "__main__":
    main()
