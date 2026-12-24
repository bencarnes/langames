"""
scorched.py - a networked reimplementation of Scorched Earth (1991).
Requires pygame-ce:  pip install pygame-ce

Everyone on the LAN who runs this lands in the same lobby. Tanks take turns on
destructible, collapsing terrain; between rounds you spend your winnings in the
shop. The highest score after the last round wins. Add bots to play solo.

    python scorched.py --name alice
    python scorched.py --name alice --bots 2 --rounds 3

Controls
    Lobby   Enter ready    A / D add / remove bot    + / - rounds
    Battle  Left / Right   rotate barrel  (hold Shift for faster)
            Up / Down      adjust power   (limited by your health)
            Tab            next weapon    (Shift+Tab previous)
            Space          fire
            S              raise best shield
            B              use battery (+30 health)
    Shop    Up / Down      select         Right buy    Left sell
            Enter          done shopping
    Any     Esc            quit

Networking model (built on lan_peers.py, stdlib only):
  * One peer is the host and owns the game state. It rebroadcasts the whole
    state several times a second, so a lost packet simply fixes itself. Every
    peer keeps a copy, which is why anyone can take over if the host leaves.
  * Player actions are numbered and resent until the state acknowledges them.
  * A shot is sent as its parameters plus an RNG seed. Every peer simulates it
    locally for smooth animation; the host's result is final, and the terrain
    checksum in the state triggers a re-download if a peer ever disagrees.
"""

from __future__ import annotations

import argparse
import base64
import getpass
import math
import random
import time
import uuid
import zlib
from array import array

from lan_peers import LanNode

APP_ID = "scorched-lan-v1"

W, H = 1000, 640
FPS = 60
DT = 1 / 120                # fixed simulation step
GRAVITY = 250.0             # px/s^2
POWER_SCALE = 0.75          # power 1000 -> 750 px/s
WIND_SCALE = 1.6            # wind 1 -> 1.6 px/s^2 sideways
MAX_WIND = 40
BEDROCK = 10                # this much terrain can never be removed
FLOOR = H - BEDROCK
TANK_HALF, TANK_H, TANK_REACH = 12, 14, 12
BARREL = 16
FALL_SAFE = 10              # px a tank can drop without damage
FALL_DAMAGE = 0.5           # health per px beyond that

MAX_PLAYERS = 10
START_MONEY = 15000
MONEY_PER_DAMAGE = 60
KILL_BONUS = 5000
SURVIVE_BONUS = 2000
WIN_BONUS = 5000
INTEREST = 0.05
TURN_SECS = 45.0
SHOP_SECS = 60.0
RESULTS_SECS = 5.0
OVER_SECS = 15.0
BOT_THINK = 1.2

SNAP_INTERVAL = 0.2
AIM_INTERVAL = 0.08
RESEND_INTERVAL = 0.25
FIND_HOST_SECS = 2.5        # listen this long before starting a new game

BOT_NAMES = ["Moron", "Shooter", "Poolshark", "Tosser", "Chooser", "Spoiler", "Cyborg", "Killer"]

# key: name, price, pack size, kind, blast radius, damage. Price 0 = not sold.
WEAPONS = {
    "baby":    ("Baby Missile", 0,     0,  "blast",    22, 35),
    "missile": ("Missile",      1875,  5,  "blast",    36, 60),
    "bnuke":   ("Baby Nuke",    10000, 3,  "blast",    62, 90),
    "nuke":    ("Nuke",         12000, 1,  "blast",    100, 130),
    "mirv":    ("MIRV",         10000, 3,  "mirv",     0,  0),
    "funky":   ("Funky Bomb",   7000,  2,  "funky",    34, 50),
    "napalm":  ("Napalm",       10000, 3,  "napalm",   0,  0),
    "roller":  ("Roller",       5000,  5,  "roller",   40, 70),
    "leap":    ("Leapfrog",     6000,  3,  "leap",     28, 45),
    "riot":    ("Riot Bomb",    3000,  5,  "riot",     55, 0),
    "dirt":    ("Dirt Ball",    2500,  5,  "dirt",     40, 0),
    "tonne":   ("Ton of Dirt",  5000,  2,  "dirt",     80, 0),
    "tracer":  ("Tracer",       300,   10, "tracer",   0,  0),
    "mirv_w":  ("MIRV warhead", 0,     0,  "blast",    30, 50),
    "funky_f": ("Funky bomblet", 0,    0,  "blast",    22, 28),
}
# key: name, price, pack size, description
ITEMS = {
    "para":   ("Parachute",    2000, 3, "automatic: no falling damage"),
    "shield": ("Shield",       4000, 3, "absorbs 50 damage (S)"),
    "heavy":  ("Heavy Shield", 9000, 2, "absorbs 150 damage (S)"),
    "batt":   ("Battery",      3000, 3, "+30 health (B)"),
}
SHIELD_VALUE = {"shield": 50, "heavy": 150}
BATTERY_HEAL = 30
SHOP = [k for k, w in WEAPONS.items() if w[1] > 0] + list(ITEMS)
WEAPON_ORDER = ["baby"] + [k for k, w in WEAPONS.items() if w[1] > 0]


def shop_entry(key: str) -> tuple[str, int, int]:
    e = WEAPONS.get(key) or ITEMS[key]
    return e[0], e[1], e[2]


# -------------------------------------------------------------------- terrain

def generate_heights(seed: int) -> list[int]:
    """Rolling hills: the surface y of each column (screen coords, y grows down)."""
    rng = random.Random(seed)
    waves = [(rng.uniform(0.002, 0.005), rng.uniform(0, 6.28), rng.uniform(60, 120)),
             (rng.uniform(0.006, 0.012), rng.uniform(0, 6.28), rng.uniform(25, 60)),
             (rng.uniform(0.018, 0.035), rng.uniform(0, 6.28), rng.uniform(4, 14))]
    base = rng.uniform(H * 0.55, H * 0.68)
    out = []
    for x in range(W):
        y = base + sum(a * math.sin(f * x + p) for f, p, a in waves)
        out.append(int(min(FLOOR - 30, max(170, y))))
    return out


class Terrain:
    """Each column is a sorted list of solid [top, bottom) runs.

    Normally a column is one run reaching the bottom of the screen. Explosions
    can leave dirt hanging over a gap; settle() lets it drop back down. Once
    settled the whole terrain is just one height per column, which is what
    gets synced over the network.
    """

    def __init__(self, heights: list[int]):
        self.load(heights)

    def load(self, heights: list[int]) -> None:
        self.cols = [[[int(t), H]] for t in heights]
        self.dirty = set(range(W))          # columns the renderer must redraw
        self.loose: set[int] = set()        # columns with dirt still falling

    def heights(self) -> list[int]:
        return [c[0][0] for c in self.cols]

    def packed(self) -> bytes:
        return array("H", self.heights()).tobytes()

    def crc(self) -> int:
        return zlib.crc32(self.packed())

    def top(self, x: float) -> int:
        return self.cols[max(0, min(W - 1, int(x)))][0][0]

    def solid(self, x: float, y: float) -> bool:
        ix = int(x)
        if not 0 <= ix < W:
            return False
        for a, b in self.cols[ix]:
            if a <= y < b:
                return True
        return False

    def _span(self, cx, cy, r):
        for x in range(max(0, math.ceil(cx - r)), min(W - 1, math.floor(cx + r)) + 1):
            h = math.sqrt(max(0.0, r * r - (x - cx) ** 2))
            yield x, int(cy - h), int(cy + h) + 1

    def carve(self, cx: float, cy: float, r: float) -> None:
        for x, y0, y1 in self._span(cx, cy, r):
            y1 = min(y1, FLOOR)
            if y1 <= y0:
                continue
            new = []
            for a, b in self.cols[x]:
                if b <= y0 or a >= y1:
                    new.append([a, b])
                    continue
                if a < y0:
                    new.append([a, y0])
                if b > y1:
                    new.append([y1, b])
            self.cols[x] = new
            self.dirty.add(x)
            if len(new) > 1:
                self.loose.add(x)

    def fill(self, cx: float, cy: float, r: float) -> None:
        for x, y0, y1 in self._span(cx, cy, r):
            y0, y1 = max(0, y0), min(H, y1)
            if y1 <= y0:
                continue
            new = []
            for a, b in sorted(self.cols[x] + [[y0, y1]]):
                if new and a <= new[-1][1]:
                    new[-1][1] = max(new[-1][1], b)
                else:
                    new.append([a, b])
            self.cols[x] = new
            self.dirty.add(x)
            if len(new) > 1:
                self.loose.add(x)

    def settle(self, step: int) -> bool:
        """Drop floating dirt by `step` px. Returns True if anything moved."""
        for x in list(self.loose):
            col = self.cols[x]
            for i in range(len(col) - 2, -1, -1):
                seg, below = col[i], col[i + 1]
                d = min(step, below[0] - seg[1])
                seg[0] += d
                seg[1] += d
                if seg[1] >= below[0]:
                    below[0] = seg[0]
                    del col[i]
            self.dirty.add(x)
            if len(col) < 2:
                self.loose.discard(x)
        return bool(self.loose)


# ----------------------------------------------------------------- simulation

class Sim:
    """Plays out one shot. Pure and seeded, so every peer gets the same result."""

    def __init__(self, terrain: Terrain, tanks: dict, shot: dict, wind: float, wall: str):
        self.t = terrain
        self.tanks = tanks                  # id -> {x, y, hp, shield, para, alive}
        self.shot = shot
        self.shooter = shot["pid"]
        self.wind, self.wall = wind, wall
        self.rng = random.Random(shot["seed"])
        self.projectiles: list[dict] = []
        self.blasts: list[dict] = []
        self.fires: list[dict] = []
        self.segments: list[tuple] = []     # trail lines for the renderer
        self.earned = 0
        self.kills: list[str] = []
        self.clock = self.quiet = 0.0
        self.ticks = 0
        self.done = False

        tank = tanks[self.shooter]
        a = math.radians(shot["angle"])
        speed = shot["power"] * POWER_SCALE
        self.launch(tank["x"] + math.cos(a) * BARREL, tank["y"] - TANK_H + 4 - math.sin(a) * BARREL,
                    math.cos(a) * speed, -math.sin(a) * speed, shot["wk"], safe=True)

    def launch(self, x, y, vx, vy, wk, safe=False):
        self.projectiles.append({"x": x, "y": y, "vx": vx, "vy": vy, "wk": wk, "age": 0.0,
                                 "safe": safe, "hops": 3, "dir": 0})

    # ------------------------------------------------------------- stepping

    def step(self) -> None:
        if self.done:
            return
        self.ticks += 1
        self.clock += DT
        if self.clock > 45:                 # failsafe: nothing should fly this long
            self.projectiles.clear()
        for p in list(self.projectiles):
            self.step_projectile(p)
        if self.fires:
            self.step_fires()
        for b in self.blasts:
            b["age"] += DT
        self.blasts = [b for b in self.blasts if b["age"] < b["dur"]]
        if self.projectiles or self.fires or self.blasts:
            return

        moved = self.t.settle(2)
        moved = self.step_tanks() or moved
        if moved:
            self.quiet = 0.0
            return
        dead = [tid for tid, tk in self.tanks.items() if tk["alive"] and tk["hp"] <= 0]
        for tid in dead:                    # a dying tank can take its neighbours along
            tk = self.tanks[tid]
            tk["alive"] = False
            self.kills.append(tid)
            self.explode(tk["x"], tk["y"] - 6, 34, 40)
        if dead:
            self.quiet = 0.0
            return
        self.quiet += DT
        self.done = self.quiet >= 0.4

    def step_projectile(self, p: dict) -> None:
        p["age"] += DT
        if p["dir"]:
            self.step_roller(p)
            return
        kind = WEAPONS[p["wk"]][3]
        x0, y0 = p["x"], p["y"]
        p["vx"] += self.wind * WIND_SCALE * DT
        p["vy"] += GRAVITY * DT
        p["x"] += p["vx"] * DT
        p["y"] += p["vy"] * DT
        joined = True
        if self.wall == "wrap" and not 0 <= p["x"] < W:
            p["x"] %= W
            joined = False
        elif self.wall == "bounce" and not 0 <= p["x"] < W:
            p["x"] = max(0.0, min(W - 0.01, p["x"]))
            p["vx"] *= -0.8
        elif not -40 <= p["x"] <= W + 40:
            self.projectiles.remove(p)
            return
        if joined:
            self.segments.append((x0, y0, p["x"], p["y"]))

        if kind == "mirv" and p["vy"] >= 0:     # splits at the top of its arc
            self.projectiles.remove(p)
            for i in range(-2, 3):
                self.launch(p["x"], p["y"], p["vx"] + i * 45, p["vy"], "mirv_w")
            return
        hit_tank = any(not (tid == self.shooter and p["safe"] and p["age"] < 0.25)
                       and abs(p["x"] - tk["x"]) <= TANK_HALF and tk["y"] - TANK_H <= p["y"] <= tk["y"] + 2
                       for tid, tk in self.alive())
        if hit_tank or self.t.solid(p["x"], p["y"]):
            self.impact(p, kind)

    def step_roller(self, p: dict) -> None:
        nx = p["x"] + p["dir"] * 1.5
        gy = self.t.top(nx)
        touching = any(abs(nx - tk["x"]) <= TANK_HALF + 2 and abs(gy - tk["y"]) < TANK_H
                       for _, tk in self.alive())
        if touching or gy < p["y"] - 1 or not 0 <= nx < W or p["age"] > 8:
            self.projectiles.remove(p)
            self.detonate(p, p["x"], self.t.top(p["x"]))
            return
        self.segments.append((p["x"], p["y"], nx, gy))
        p["x"], p["y"] = nx, gy

    def step_fires(self) -> None:
        for f in self.fires:
            f["life"] -= DT
            x = f["x"]
            here, left, right = self.t.top(x), self.t.top(x - 2), self.t.top(x + 2)
            if max(left, right) > here:         # flame runs downhill
                f["x"] = max(0.0, min(W - 1.0, x + (0.5 if right >= left else -0.5)))
        self.fires = [f for f in self.fires if f["life"] > 0]
        if self.ticks % 12 == 0:
            for tid, tk in self.alive():
                n = sum(abs(f["x"] - tk["x"]) < TANK_HALF + 6 and abs(self.t.top(f["x"]) - tk["y"]) < 20
                        for f in self.fires)
                if n:
                    self.hurt(tid, min(n, 3))

    def step_tanks(self) -> bool:
        moved = False
        for _, tk in self.alive():
            ground = min(self.t.top(tk["x"] + dx) for dx in (-TANK_HALF + 2, 0, TANK_HALF - 2))
            if tk["y"] > ground:                # dirt landed on us: climb out
                tk["y"] = ground
                tk["fall_from"] = None
            elif tk["y"] < ground:
                moved = True
                if tk.get("fall_from") is None:
                    tk["fall_from"] = tk["y"]
                drop = tk["y"] - tk["fall_from"]
                if drop > FALL_SAFE and not tk.get("chute") and tk["para"] > 0:
                    tk["para"] -= 1
                    tk["chute"] = True
                tk["y"] = min(ground, tk["y"] + (0.5 if tk.get("chute") else 2))
            elif tk.get("fall_from") is not None:
                drop = tk["y"] - tk["fall_from"]
                if drop > FALL_SAFE and not tk.get("chute"):
                    self.hurt_tank_only(tk, int((drop - FALL_SAFE) * FALL_DAMAGE))
                tk["fall_from"] = None
                tk["chute"] = False
        return moved

    # -------------------------------------------------------------- effects

    def alive(self):
        return [(tid, tk) for tid, tk in self.tanks.items() if tk["alive"]]

    def hurt_tank_only(self, tk: dict, amount: int) -> int:
        blocked = min(tk["shield"], amount)
        tk["shield"] -= blocked
        lost = min(tk["hp"], amount - blocked)
        tk["hp"] -= lost
        return lost

    def hurt(self, tid: str, amount: int) -> None:
        lost = self.hurt_tank_only(self.tanks[tid], amount)
        if tid != self.shooter:
            self.earned += lost * MONEY_PER_DAMAGE

    def explode(self, x, y, r, damage, style="fire") -> None:
        self.t.carve(x, y, r)
        self.blasts.append({"x": x, "y": y, "r": r, "age": 0.0, "dur": 0.45 + r / 120, "style": style})
        if not damage:
            return
        reach = r + TANK_REACH
        for tid, tk in self.alive():
            d = math.hypot(tk["x"] - x, tk["y"] - 6 - y)
            if d < reach:
                self.hurt(tid, int(damage * (1 - (d / reach) ** 2)))

    def impact(self, p: dict, kind: str) -> None:
        if kind == "roller":
            left, right = self.t.top(p["x"] - 6), self.t.top(p["x"] + 6)
            if left == right:
                self.projectiles.remove(p)
                self.detonate(p, p["x"], p["y"])
            else:
                p["dir"] = 1 if right > left else -1
                p["y"] = self.t.top(p["x"])
            return
        if kind == "leap":
            self.detonate(p, p["x"], p["y"])
            p["hops"] -= 1
            if p["hops"] > 0:
                p["y"] -= 3
                p["vy"] = -min(abs(p["vy"]) * 0.7, 260)
                p["vx"] *= 0.8
                p["safe"] = False
                return
            self.projectiles.remove(p)
            return
        self.projectiles.remove(p)
        self.detonate(p, p["x"], p["y"])

    def detonate(self, p: dict, x, y) -> None:
        _, _, _, kind, r, damage = WEAPONS[p["wk"]]
        if kind == "funky":
            self.explode(x, y, r, damage)
            for _ in range(6):
                self.launch(x, y - 4, self.rng.uniform(-170, 170), self.rng.uniform(-300, -140), "funky_f")
        elif kind == "napalm":
            for i in range(14):
                self.fires.append({"x": max(0.0, min(W - 1.0, x + (i - 6.5) * 6)),
                                   "life": self.rng.uniform(2.5, 4.0)})
        elif kind == "dirt":
            self.t.fill(x, y, r)
            self.blasts.append({"x": x, "y": y, "r": r, "age": 0.0, "dur": 0.35, "style": "dirt"})
        elif kind == "riot":
            self.explode(x, y, r, 0, "riot")
        elif kind != "tracer":
            self.explode(x, y, r, damage)


def flight_landing(terrain: Terrain, x, y, angle, power, wind) -> tuple[float, float]:
    """Coarse trajectory for bot aiming; ignores walls."""
    a = math.radians(angle)
    vx, vy = math.cos(a) * power * POWER_SCALE, -math.sin(a) * power * POWER_SCALE
    dt = 1 / 20
    for _ in range(400):
        vx += wind * WIND_SCALE * dt
        vy += GRAVITY * dt
        x += vx * dt
        y += vy * dt
        if not -20 <= x <= W + 20:
            break
        if terrain.solid(x, y):
            break
    return x, y


# -------------------------------------------------------------------- session

class Session:
    """Network and game rules, with no graphics. `s` is the shared game state."""

    def __init__(self, name: str, rounds: int = 5, bots: int = 0):
        self.node = LanNode(name, app_id=APP_ID).start()
        self.id, self.name = self.node.id, name
        self.started = time.time()
        self.born = time.monotonic()
        self.want_rounds, self.want_bots = rounds, bots

        self.host_id: str | None = None
        self.host_key: list | None = None
        self.last_seq = -1
        self.s: dict | None = None
        self.terrain = Terrain([H] * W)
        self.sim: Sim | None = None
        self.sim_id = -1
        self.sim_accum = 0.0
        self.rush = False

        self.outbox: list[dict] = []        # commands waiting for an ack
        self.next_cid = 1
        self.last_resend = self.last_snap = self.last_terrain_req = 0.0
        self.deadline = 0.0
        self.bot_at: float | None = None
        self.changed = False

    @property
    def is_host(self) -> bool:
        return self.host_id == self.id

    def me(self) -> dict | None:
        return self.s["players"].get(self.id) if self.s else None

    def stop(self) -> None:
        self.node.stop()

    def tick(self, dt: float) -> None:
        self.handle_network()
        self.elect()
        if self.is_host:
            self.host_tick()
        elif self.outbox and time.monotonic() - self.last_resend > RESEND_INTERVAL:
            self.send_head()
        self.advance_sim(dt)
        if self.is_host:
            self.host_finish_shot()
            now = time.monotonic()
            if self.changed or now - self.last_snap >= SNAP_INTERVAL:
                self.send_snap()

    # ------------------------------------------------------------- election

    def elect(self) -> None:
        if self.is_host:
            return
        if self.host_id is None:
            if time.monotonic() - self.born >= FIND_HOST_SECS:
                self.become_host()
        elif self.host_id not in self.node.peers:
            order = self.s["order"] if self.s else []
            for pid in order:
                if pid == self.id:
                    self.become_host()
                    return
                if pid in self.node.peers and not self.s["players"][pid]["bot"]:
                    self.host_id = pid
                    return
            self.become_host()

    def become_host(self) -> None:
        self.host_id = self.id
        self.host_key = [self.started, self.id]
        if self.s is None:
            self.s = self.new_state()
            self.add_player(self.id, self.name)
            for _ in range(self.want_bots):
                self.add_bot()
        else:
            self.deadline = time.monotonic() + self.s["left"]
            if self.s["phase"] == "shot" and self.sim is None:
                self.s["shot"] = None           # we never saw that shot; move on
                self.next_turn()
        self.bot_at = None
        for cmd in self.outbox:
            self.apply_command(self.id, cmd)
        self.outbox.clear()
        self.changed = True

    def new_state(self) -> dict:
        return {"phase": "lobby", "round": 0, "rounds": self.want_rounds, "wind": 0, "wall": "open",
                "turn": None, "turn_no": 0, "turn_order": [], "left": 0.0, "shot": None, "next_shot": 1,
                "order": [], "players": {}, "seed": 0, "th": self.terrain.crc(), "msg": "", "seq": 0}

    # ---------------------------------------------------------- player list

    def add_player(self, pid: str, name: str, bot: bool = False) -> None:
        s = self.s
        used = {p["c"] for p in s["players"].values()}
        color = next((c for c in range(MAX_PLAYERS * 2) if c not in used), 0)
        s["order"].append(pid)
        s["players"][pid] = {"name": name, "bot": bot, "c": color, "ack": 0, "ready": False,
                             "score": 0, "money": START_MONEY, "kills": 0, "inv": {},
                             "x": 0.0, "y": 0.0, "hp": 0, "shield": 0, "alive": False,
                             "angle": 90.0, "power": 500.0, "wk": "baby", "miss": 1.0}
        self.changed = True

    def add_bot(self) -> None:
        s = self.s
        if len(s["players"]) >= MAX_PLAYERS:
            return
        used = {p["name"] for p in s["players"].values()}
        name = next((n for n in BOT_NAMES if n not in used), f"Bot{len(s['players'])}")
        self.add_player("bot-" + uuid.uuid4().hex[:8], name, bot=True)

    def remove_player(self, pid: str) -> None:
        s = self.s
        p = s["players"].pop(pid, None)
        if pid in s["order"]:
            s["order"].remove(pid)
        if p and s["turn"] == pid and s["phase"] == "aim":
            self.next_turn()
        self.changed = True

    def reconcile_players(self) -> None:
        s = self.s
        peers = dict(self.node.peers)
        for pid, peer in peers.items():
            if pid not in s["players"] and len(s["players"]) < MAX_PLAYERS:
                self.add_player(pid, peer.name)
        for pid, p in list(s["players"].items()):
            if not p["bot"] and pid != self.id and pid not in peers:
                self.remove_player(pid)

    # ------------------------------------------------------------- commands

    def command(self, op: str, **kw) -> None:
        cmd = {"cid": self.next_cid, "op": op, **kw}
        self.next_cid += 1
        if self.is_host:
            self.apply_command(self.id, cmd)
        else:
            self.outbox.append(cmd)
            if len(self.outbox) == 1:
                self.send_head()

    def send_head(self) -> None:
        self.last_resend = time.monotonic()
        if self.outbox and self.host_id:
            self.node.send(self.host_id, {"t": "cmd", **self.outbox[0]})

    def apply_command(self, pid: str, d: dict) -> None:
        s, p = self.s, self.s["players"].get(pid)
        if p is None or d["cid"] <= p["ack"]:
            return
        p["ack"] = d["cid"]
        self.changed = True
        op = d["op"]
        if op == "ready":
            p["ready"] = bool(d["on"])
        elif op == "rounds" and s["phase"] == "lobby":
            s["rounds"] = max(1, min(20, s["rounds"] + int(d["by"])))
        elif op == "bot_add" and s["phase"] == "lobby":
            self.add_bot()
        elif op == "bot_del" and s["phase"] == "lobby":
            bots = [q for q in s["order"] if s["players"][q]["bot"]]
            if bots:
                self.remove_player(bots[-1])
        elif op == "buy" and s["phase"] == "shop":
            self.buy(p, d["key"])
        elif op == "sell" and s["phase"] == "shop":
            self.sell(p, d["key"])
        elif s["phase"] == "aim" and s["turn"] == pid and d.get("turn") == s["turn_no"]:
            if op == "fire":
                self.fire(pid, d["a"], d["p"], d["w"])
            elif op == "shield":
                for key in ("heavy", "shield"):
                    if p["inv"].get(key, 0) > 0:
                        p["inv"][key] -= 1
                        p["shield"] = max(p["shield"], SHIELD_VALUE[key])
                        break
            elif op == "battery" and p["inv"].get("batt", 0) > 0 and p["hp"] < 100:
                p["inv"]["batt"] -= 1
                p["hp"] = min(100, p["hp"] + BATTERY_HEAL)

    def buy(self, p: dict, key: str) -> None:
        if key in SHOP:
            _, price, qty = shop_entry(key)
            if p["money"] >= price:
                p["money"] -= price
                p["inv"][key] = p["inv"].get(key, 0) + qty

    def sell(self, p: dict, key: str) -> None:
        if key in SHOP and p["inv"].get(key, 0) > 0:
            _, price, qty = shop_entry(key)
            p["inv"][key] -= 1
            p["money"] += price // qty // 2

    # ---------------------------------------------------------- host: rules

    def host_tick(self) -> None:
        s = self.s
        self.reconcile_players()
        now = time.monotonic()
        s["left"] = max(0.0, self.deadline - now)
        phase = s["phase"]
        humans = [p for p in s["players"].values() if not p["bot"]]

        if phase == "lobby":
            if len(s["players"]) >= 2 and humans and all(p["ready"] for p in humans):
                self.start_game()
        elif phase == "aim":
            turn = s["players"].get(s["turn"])
            if not turn or not turn["alive"]:
                self.next_turn()
            elif turn["bot"]:
                if self.bot_at is None:
                    self.bot_at = now + BOT_THINK
                    self.bot_plan(s["turn"])
                elif now >= self.bot_at:
                    self.bot_at = None
                    self.fire(s["turn"], turn["angle"], turn["power"], turn["wk"])
            elif s["left"] <= 0:
                s["msg"] = f"{turn['name']} ran out of time"
                self.next_turn()
        elif phase == "results" and s["left"] <= 0:
            if s["round"] >= s["rounds"]:
                self.set_phase("over", OVER_SECS)
                best = max(s["players"].values(), key=lambda p: (p["score"], p["money"]), default=None)
                s["msg"] = f"{best['name']} wins the war!" if best else ""
            else:
                self.open_shop()
        elif phase == "shop":
            if s["left"] <= 0 or (humans and all(p["ready"] for p in humans)):
                self.start_round()
        elif phase == "over" and s["left"] <= 0:
            self.to_lobby()

    def set_phase(self, phase: str, secs: float) -> None:
        self.s["phase"] = phase
        self.s["left"] = secs
        self.deadline = time.monotonic() + secs
        self.changed = True

    def start_game(self) -> None:
        s = self.s
        s["round"] = 0
        for p in s["players"].values():
            p.update(score=0, kills=0, money=START_MONEY, inv={}, ready=False)
        self.open_shop()

    def to_lobby(self) -> None:
        s = self.s
        s["round"], s["turn"], s["msg"] = 0, None, ""
        for p in s["players"].values():
            p.update(ready=False, alive=False)
        self.set_phase("lobby", 0.0)

    def open_shop(self) -> None:
        s = self.s
        for p in s["players"].values():
            p["ready"] = False
            if s["round"]:
                p["money"] += int(p["money"] * INTEREST)
            if p["bot"]:
                self.bot_shop(p)
        self.set_phase("shop", SHOP_SECS)

    def start_round(self) -> None:
        s = self.s
        s["round"] += 1
        s["seed"] = random.randrange(1 << 30)
        s["wall"] = random.choice(["open", "wrap", "bounce"])
        s["wind"] = random.randint(-MAX_WIND, MAX_WIND)
        heights = generate_heights(s["seed"])

        ids = list(s["order"])
        random.shuffle(ids)
        gap = W / len(ids)
        for i, pid in enumerate(ids):
            x = int(gap * (i + 0.5) + random.uniform(-gap * 0.2, gap * 0.2))
            x = max(TANK_HALF + 4, min(W - TANK_HALF - 5, x))
            for c in range(x - TANK_HALF - 2, x + TANK_HALF + 3):
                heights[c] = heights[x]
            s["players"][pid].update(x=float(x), y=float(heights[x]), hp=100, shield=0, alive=True,
                                     ready=False, miss=1.0,
                                     angle=60.0 if x < W / 2 else 120.0)
        self.terrain.load(heights)
        s["th"] = self.terrain.crc()
        s["turn_order"] = ids
        s["turn"], s["shot"], s["msg"] = None, None, ""
        self.next_turn()

    def next_turn(self) -> None:
        s = self.s
        order = [pid for pid in s["turn_order"]
                 if pid in s["players"] and s["players"][pid]["alive"]]
        if len(order) < 2:
            self.end_round(order)
            return
        if s["turn"] in s["turn_order"]:
            i = s["turn_order"].index(s["turn"])
            after = s["turn_order"][i + 1:] + s["turn_order"][:i + 1]
            s["turn"] = next(pid for pid in after if pid in order)
        else:
            s["turn"] = order[0]
        s["turn_no"] += 1
        s["wind"] = max(-MAX_WIND, min(MAX_WIND, s["wind"] + random.randint(-4, 4)))
        self.bot_at = None
        self.set_phase("aim", TURN_SECS)

    def fire(self, pid: str, angle, power, wk) -> None:
        s, p = self.s, self.s["players"][pid]
        if wk != "baby":
            if p["inv"].get(wk, 0) <= 0:
                wk = "baby"
            else:
                p["inv"][wk] -= 1
        angle = max(0.0, min(180.0, float(angle)))
        power = max(0.0, min(p["hp"] * 10.0, float(power)))
        p.update(angle=angle, power=power, wk=wk)
        s["shot"] = {"id": s["next_shot"], "pid": pid, "angle": angle, "power": power, "wk": wk,
                     "seed": random.randrange(1 << 30)}
        s["next_shot"] += 1
        s["msg"] = ""
        self.set_phase("shot", 0.0)
        self.begin_sim(s["shot"])

    def host_finish_shot(self) -> None:
        s, sim = self.s, self.sim
        if not sim or not sim.done or s["phase"] != "shot":
            return
        self.sim = None
        shooter = s["players"].get(sim.shooter)
        names = []
        for pid, tk in sim.tanks.items():
            p = s["players"].get(pid)
            if p:
                p.update(x=tk["x"], y=tk["y"], hp=tk["hp"], shield=tk["shield"], alive=tk["alive"])
                p["inv"]["para"] = tk["para"]
        for pid in sim.kills:
            p = s["players"].get(pid)
            names.append(p["name"] if p else "?")
            if shooter:
                if pid == sim.shooter:
                    shooter["score"] -= 1
                else:
                    shooter["score"] += 1
                    shooter["kills"] += 1
                    shooter["money"] += KILL_BONUS
        if shooter:
            shooter["money"] += sim.earned
            if names:
                s["msg"] = f"{shooter['name']} destroyed {', '.join(names)}"
        s["shot"] = None
        s["th"] = self.terrain.crc()
        self.next_turn()

    def end_round(self, survivors: list[str]) -> None:
        s = self.s
        for pid in survivors:
            p = s["players"][pid]
            p["money"] += SURVIVE_BONUS + WIN_BONUS
            p["score"] += 1
        s["turn"] = None
        names = [s["players"][pid]["name"] for pid in survivors]
        kills = s["msg"]
        s["msg"] = (f"{names[0]} survives round {s['round']}!" if names
                    else f"Nobody survives round {s['round']}!")
        if kills:
            s["msg"] = f"{kills}. {s['msg']}"
        self.set_phase("results", RESULTS_SECS)

    # ----------------------------------------------------------- host: bots

    def bot_shop(self, p: dict) -> None:
        wish = ["shield", "missile", "para", "bnuke", "mirv", "funky", "napalm", "roller", "nuke", "heavy"]
        for _ in range(6):
            options = [k for k in wish if shop_entry(k)[1] <= p["money"]]
            if not options:
                break
            self.buy(p, random.choice(options[:6]))

    def bot_plan(self, pid: str) -> None:
        s, p = self.s, self.s["players"][pid]
        foes = [q for qid, q in s["players"].items() if qid != pid and q["alive"]]
        if not foes:
            return
        target = min(foes, key=lambda q: abs(q["x"] - p["x"]) + random.uniform(0, 250))
        distance = abs(target["x"] - p["x"])
        if p["shield"] <= 0 and p["hp"] < 60:
            for key in ("heavy", "shield"):
                if p["inv"].get(key, 0) > 0:
                    p["inv"][key] -= 1
                    p["shield"] = SHIELD_VALUE[key]
                    break

        best = (1e9, 90.0, 300.0)
        y0 = p["y"] - TANK_H
        for angle in range(35, 146, 10):
            if (target["x"] > p["x"]) != (angle < 90):
                continue
            for power in range(160, int(p["hp"] * 10) + 1, 30):
                x, _ = flight_landing(self.terrain, p["x"], y0, angle, power, s["wind"])
                best = min(best, (abs(x - target["x"]), float(angle), float(power)))
        miss = p["miss"]
        p["miss"] = max(0.1, miss * 0.7)

        armed = [k for k in ("nuke", "bnuke", "mirv", "funky", "napalm", "roller", "missile")
                 if p["inv"].get(k, 0) > 0 and WEAPONS[k][4] * 1.3 < distance]
        p.update(angle=max(0.0, min(180.0, best[1] + random.gauss(0, 5 * miss))),
                 power=max(100.0, min(p["hp"] * 10.0, best[2] + random.gauss(0, 35 * miss))),
                 wk=armed[0] if armed and miss < 0.8 else "baby")
        self.changed = True

    # ----------------------------------------------------------- simulation

    def begin_sim(self, shot: dict) -> None:
        tanks = {pid: {"x": p["x"], "y": p["y"], "hp": p["hp"], "shield": p["shield"],
                       "para": p["inv"].get("para", 0), "alive": p["alive"]}
                 for pid, p in self.s["players"].items() if p["alive"] or pid == shot["pid"]}
        self.sim = Sim(self.terrain, tanks, shot, self.s["wind"], self.s["wall"])
        self.sim_id = shot["id"]
        self.sim_accum = 0.0
        self.rush = False

    def advance_sim(self, dt: float) -> None:
        if not self.sim:
            return
        self.sim_accum += dt * (12 if self.rush else 1)
        while self.sim_accum >= DT and not self.sim.done:
            self.sim.step()
            self.sim_accum -= DT
        if self.sim.done:
            self.sim_accum = 0.0
            if self.rush and not self.is_host:
                self.sim = None

    def tanks_view(self) -> dict:
        """What to draw: live sim positions during a shot, the shared state otherwise."""
        out = {}
        for pid, p in (self.s["players"] if self.s else {}).items():
            tk = self.sim.tanks.get(pid) if self.sim else None
            if not p["alive"] and not tk:
                continue
            view = dict(p)
            if tk:
                view.update(tk)
            if view["alive"]:
                out[pid] = view
        return out

    # -------------------------------------------------------------- network

    def send_snap(self) -> None:
        s = self.s
        s["seq"] += 1
        self.node.broadcast({"t": "snap", "host": self.id, "hk": self.host_key, "s": s})
        self.last_snap = time.monotonic()
        self.changed = False

    def handle_network(self) -> None:
        for ev in self.node.poll():
            if ev.kind != "message":
                continue
            d, pid = ev.data or {}, ev.peer.id
            t = d.get("t")
            if t == "snap":
                self.on_snap(d)
            elif t == "cmd" and self.is_host:
                self.apply_command(pid, d)
            elif t == "aim" and self.s and self.s["turn"] == pid and pid in self.s["players"]:
                self.s["players"][pid].update(angle=d["a"], power=d["p"], wk=d["w"])
            elif t == "terrain_req" and self.is_host and not self.sim:
                data = base64.b64encode(zlib.compress(self.terrain.packed())).decode()
                self.node.send(pid, {"t": "terrain", "h": data})
            elif t == "terrain" and not self.is_host and not self.sim:
                raw = array("H")
                raw.frombytes(zlib.decompress(base64.b64decode(d["h"])))
                self.terrain.load(list(raw))
                self.after_snap()

    def on_snap(self, d: dict) -> None:
        sender = d["host"]
        if self.is_host:
            if d["hk"] >= self.host_key:
                return                          # two hosts met; the older game wins
            self.host_id, self.host_key = sender, d["hk"]
            self.last_seq = -1
        elif self.host_id is None:
            self.host_id, self.host_key = sender, d["hk"]
        elif sender != self.host_id:
            if self.host_id in self.node.peers and d["hk"] >= self.host_key:
                return
            self.host_id, self.host_key = sender, d["hk"]
            self.last_seq = -1
        s = d["s"]
        if s["seq"] <= self.last_seq:
            return
        self.last_seq = s["seq"]
        self.s = s
        me = s["players"].get(self.id)
        if me:
            self.outbox = [c for c in self.outbox if c["cid"] > me["ack"]]
        self.after_snap()

    def after_snap(self) -> None:
        s = self.s
        shot = s["shot"] if s["phase"] == "shot" else None
        if self.sim and (not shot or shot["id"] != self.sim_id):
            if shot:                            # a newer shot began: finish this one now
                while not self.sim.done:
                    self.sim.step()
                self.sim = None
            else:
                self.rush = True                # outcome is known: catch up quickly
        if self.sim:
            return
        crc = self.terrain.crc()
        if crc == s["th"]:
            if shot and shot["id"] != self.sim_id:
                self.begin_sim(shot)
        elif time.monotonic() - self.last_terrain_req > 0.3:
            self.last_terrain_req = time.monotonic()
            self.node.send(self.host_id, {"t": "terrain_req"})

    def send_aim(self, angle: float, power: float, wk: str) -> None:
        p = self.me()
        if p:
            p.update(angle=angle, power=power, wk=wk)
        self.node.broadcast({"t": "aim", "a": angle, "p": power, "w": wk})


# ------------------------------------------------------------------------- UI

PALETTE = [(255, 80, 80), (80, 220, 90), (90, 150, 255), (255, 225, 70), (255, 90, 230),
           (70, 230, 230), (255, 150, 40), (200, 170, 255), (255, 255, 255), (170, 255, 120)]
SCENES = [  # sky top, sky bottom, ground top, ground bottom
    ((10, 8, 50), (150, 50, 110), (120, 170, 60), (50, 45, 25)),
    ((20, 40, 120), (240, 170, 110), (205, 170, 90), (95, 50, 30)),
    ((0, 0, 0), (40, 30, 90), (190, 200, 225), (70, 75, 110)),
    ((70, 20, 20), (250, 150, 40), (130, 70, 50), (40, 15, 20)),
]
HUD_BG = (0, 0, 0, 150)
TEXT_DIM = (175, 175, 190)


def lerp(a, b, k):
    return tuple(int(x + (y - x) * k) for x, y in zip(a, b))


class Game:
    def __init__(self, name: str, rounds: int, bots: int):
        import pygame
        self.pg = pygame
        pygame.init()
        self.screen = pygame.display.set_mode((W, H))
        pygame.display.set_caption(f"Scorched Earth LAN - {name}")
        self.clock = pygame.time.Clock()
        self.font = pygame.font.SysFont("consolas", 15, bold=True)
        self.small = pygame.font.SysFont("consolas", 12)
        self.big = pygame.font.SysFont("consolas", 24, bold=True)
        self.huge = pygame.font.SysFont("consolas", 40, bold=True)

        self.net = Session(name, rounds, bots)
        self.running = True
        self.angle, self.power, self.wk = 60.0, 500.0, "baby"
        self.aim_turn = -1
        self.held_since: dict[int, float] = {}
        self.last_aim_sent = 0.0
        self.aim_dirty = False
        self.shop_cursor = 0
        self.scene_seed = None
        self.sky = pygame.Surface((W, H))
        self.ground_tex = pygame.Surface((W, H))
        self.ground = pygame.Surface((W, H), pygame.SRCALPHA)
        self.trails = pygame.Surface((W, H), pygame.SRCALPHA)
        self.trail_sim = -1
        self.trail_read = 0

    def run(self):
        pg = self.pg
        try:
            while self.running:
                dt = min(self.clock.tick(FPS) / 1000.0, 0.1)
                self.handle_input(dt)
                self.net.tick(dt)
                self.send_aim()
                self.draw()
                pg.display.flip()
        finally:
            self.net.stop()
            pg.quit()

    # --------------------------------------------------------------- input

    def my_turn(self) -> bool:
        s = self.net.s
        return bool(s and s["phase"] == "aim" and s["turn"] == self.net.id)

    def handle_input(self, dt: float):
        pg = self.pg
        s = self.net.s
        mods = pg.key.get_mods()
        shift = bool(mods & pg.KMOD_SHIFT)
        for ev in pg.event.get():
            if ev.type == pg.QUIT:
                self.running = False
            elif ev.type == pg.KEYDOWN:
                if ev.key == pg.K_ESCAPE:
                    self.running = False
                elif s:
                    self.key_press(ev, s, shift)
            elif ev.type == pg.KEYUP:
                self.held_since.pop(ev.key, None)

        if self.my_turn():
            self.sync_aim()
            now = time.monotonic()
            for key, since in self.held_since.items():
                if now - since > 0.2:
                    self.adjust(key, dt * (80 if shift else 25))

    def key_press(self, ev, s: dict, shift: bool):
        pg, net = self.pg, self.net
        phase = s["phase"]
        me = net.me()
        if phase == "lobby":
            if ev.key == pg.K_RETURN and me:
                net.command("ready", on=not me["ready"])
            elif ev.key == pg.K_a:
                net.command("bot_add")
            elif ev.key == pg.K_d:
                net.command("bot_del")
            elif ev.key in (pg.K_EQUALS, pg.K_PLUS, pg.K_KP_PLUS):
                net.command("rounds", by=1)
            elif ev.key in (pg.K_MINUS, pg.K_KP_MINUS):
                net.command("rounds", by=-1)
        elif phase == "shop" and me:
            key = SHOP[self.shop_cursor]
            if ev.key == pg.K_UP:
                self.shop_cursor = (self.shop_cursor - 1) % len(SHOP)
            elif ev.key == pg.K_DOWN:
                self.shop_cursor = (self.shop_cursor + 1) % len(SHOP)
            elif ev.key == pg.K_RIGHT:
                net.command("buy", key=key)
            elif ev.key == pg.K_LEFT:
                net.command("sell", key=key)
            elif ev.key == pg.K_RETURN:
                net.command("ready", on=True)
        elif self.my_turn():
            self.sync_aim()
            if ev.key in (pg.K_UP, pg.K_DOWN, pg.K_LEFT, pg.K_RIGHT):
                self.held_since[ev.key] = time.monotonic()
                self.adjust(ev.key, 1 if not shift else 5)
            elif ev.key == pg.K_TAB:
                self.cycle_weapon(-1 if shift else 1)
            elif ev.key == pg.K_SPACE:
                self.held_since.clear()
                net.command("fire", turn=s["turn_no"], a=self.angle, p=self.power, w=self.wk)
            elif ev.key == pg.K_s:
                net.command("shield", turn=s["turn_no"])
            elif ev.key == pg.K_b:
                net.command("battery", turn=s["turn_no"])

    def sync_aim(self):
        """Pick up the barrel the host set at the start of our turn."""
        s, me = self.net.s, self.net.me()
        if me and self.aim_turn != s["turn_no"]:
            self.aim_turn = s["turn_no"]
            self.angle = me["angle"]
            self.power = min(me["power"], me["hp"] * 10.0)
            if self.wk != "baby" and me["inv"].get(self.wk, 0) <= 0:
                self.wk = "baby"
            self.aim_dirty = True

    def adjust(self, key: int, amount: float):
        pg, me = self.pg, self.net.me()
        if key == pg.K_LEFT:
            self.angle = min(180.0, self.angle + amount)
        elif key == pg.K_RIGHT:
            self.angle = max(0.0, self.angle - amount)
        elif key == pg.K_UP:
            self.power = min(me["hp"] * 10.0, self.power + amount * 5)
        elif key == pg.K_DOWN:
            self.power = max(0.0, self.power - amount * 5)
        self.aim_dirty = True

    def cycle_weapon(self, by: int):
        me = self.net.me()
        owned = [k for k in WEAPON_ORDER if k == "baby" or me["inv"].get(k, 0) > 0]
        i = owned.index(self.wk) if self.wk in owned else 0
        self.wk = owned[(i + by) % len(owned)]
        self.aim_dirty = True

    def send_aim(self):
        now = time.monotonic()
        if self.my_turn() and self.aim_dirty and now - self.last_aim_sent > AIM_INTERVAL:
            self.net.send_aim(self.angle, self.power, self.wk)
            self.last_aim_sent = now
            self.aim_dirty = False

    # -------------------------------------------------------------- drawing

    def text(self, s, pos, color=(255, 255, 255), font=None, anchor="topleft"):
        img = (font or self.font).render(s, True, color)
        rect = img.get_rect(**{anchor: pos})
        self.screen.blit(img, rect)

    def outlined(self, s, pos, color, font, anchor="center"):
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1), (2, 2)):
            self.text(s, (pos[0] + dx, pos[1] + dy), (0, 0, 0), font, anchor)
        self.text(s, pos, color, font, anchor)

    def prepare_scene(self, seed: int):
        pg = self.pg
        self.scene_seed = seed
        sky0, sky1, g0, g1 = SCENES[seed % len(SCENES)]
        rng = random.Random(seed)
        for y in range(H):
            k = y / H
            pg.draw.line(self.sky, lerp(sky0, sky1, k), (0, y), (W, y))
        for _ in range(90):
            k = rng.random() ** 2
            c = lerp((255, 255, 255), sky1, k)
            self.sky.set_at((rng.randrange(W), int(k * H * 0.6)), c)
        for y in range(H):
            band = (y // 14) * 14
            pg.draw.line(self.ground_tex, lerp(g0, g1, min(1.0, max(0.0, (band - 160) / (H - 160)))), (0, y), (W, y))
        self.net.terrain.dirty = set(range(W))
        self.trails.fill((0, 0, 0, 0))

    def update_ground(self):
        t = self.net.terrain
        clear = (0, 0, 0, 0)
        for x in t.dirty:
            self.ground.fill(clear, (x, 0, 1, H))
            for a, b in t.cols[x]:
                self.ground.blit(self.ground_tex, (x, a), (x, a, 1, b - a))
        t.dirty.clear()

    def update_trails(self):
        sim = self.net.sim
        if not sim:
            return
        pg = self.pg
        if self.trail_sim != self.net.sim_id:
            self.trail_sim = self.net.sim_id
            self.trail_read = 0
            self.trails.fill((0, 0, 0, 0))
        shooter = self.net.s["players"].get(sim.shooter)
        color = PALETTE[shooter["c"] % len(PALETTE)] if shooter else (255, 255, 255)
        for x0, y0, x1, y1 in sim.segments[self.trail_read:]:
            pg.draw.line(self.trails, color + (170,), (x0, y0), (x1, y1))
        self.trail_read = len(sim.segments)

    def draw_tank(self, pid: str, t: dict, active: bool):
        pg, s = self.pg, self.screen
        color = PALETTE[t["c"] % len(PALETTE)]
        dark = lerp(color, (0, 0, 0), 0.5)
        x, y = int(t["x"]), int(t["y"])
        if pid == self.net.id and self.my_turn():
            angle = self.angle
        else:
            angle = t["angle"]
        a = math.radians(angle)
        pivot = (x, y - TANK_H + 4)
        tip = (pivot[0] + math.cos(a) * BARREL, pivot[1] - math.sin(a) * BARREL)
        pg.draw.line(s, dark, pivot, tip, 4)
        pg.draw.line(s, color, pivot, tip, 2)
        pg.draw.circle(s, color, pivot, 6, draw_top_left=True, draw_top_right=True)
        pg.draw.polygon(s, color, [(x - TANK_HALF, y - 9), (x + TANK_HALF, y - 9),
                                   (x + TANK_HALF - 2, y - 3), (x - TANK_HALF + 2, y - 3)])
        pg.draw.rect(s, dark, (x - TANK_HALF + 1, y - 4, TANK_HALF * 2 - 2, 4), border_radius=2)
        if t.get("shield", 0) > 0:
            pg.draw.circle(s, (120, 220, 255), (x, y - 8), 20, 1)
            pg.draw.circle(s, (120, 220, 255), (x, y - 8), 21 + (t["shield"] > 50), 1)
        if t.get("chute"):
            pg.draw.arc(s, (255, 255, 255), (x - 18, y - 46, 36, 30), 0, math.pi, 3)
            pg.draw.line(s, (255, 255, 255), (x - 18, y - 31), (x, y - 10))
            pg.draw.line(s, (255, 255, 255), (x + 18, y - 31), (x, y - 10))
        ly = y - 34
        pg.draw.rect(s, (0, 0, 0), (x - 16, ly, 32, 5))
        hp = max(0, int(t["hp"]))
        pg.draw.rect(s, lerp((255, 60, 40), (70, 230, 80), hp / 100), (x - 15, ly + 1, hp * 30 // 100, 3))
        self.outlined(t["name"][:12], (x, ly - 8), color, self.small)
        if active:
            py = ly - 18 + int(math.sin(time.monotonic() * 6) * 3)
            pg.draw.polygon(s, color, [(x - 7, py - 7), (x + 7, py - 7), (x, py)])

    def draw_effects(self):
        pg, s, sim = self.pg, self.screen, self.net.sim
        if not sim:
            return
        now = time.monotonic()
        for f in sim.fires:
            x, y = int(f["x"]), self.net.terrain.top(f["x"])
            h = 5 + int(4 * math.sin(now * 25 + x))
            pg.draw.circle(s, (255, 90, 20), (x, y - h // 2), h)
            pg.draw.circle(s, (255, 220, 70), (x, y - h // 3), max(1, h // 2))
        for b in sim.blasts:
            k = b["age"] / b["dur"]
            pos = (int(b["x"]), int(b["y"]))
            r = max(1, int(b["r"] * min(1.0, k * 3)))
            if b["style"] == "dirt":
                pg.draw.circle(s, lerp((170, 120, 70), (70, 45, 30), k), pos, r, 3)
            elif b["style"] == "riot":
                pg.draw.circle(s, lerp((255, 255, 255), (120, 120, 255), k), pos, r, 2)
            else:
                for i, c in enumerate(((255, 40, 20), (255, 150, 30), (255, 240, 120), (255, 255, 255))):
                    cr = int(r * (1 - i * 0.24) * (1 - k * k * 0.5))
                    if cr > 0:
                        pg.draw.circle(s, c, pos, cr)
        for p in sim.projectiles:
            x, y = int(p["x"]), int(p["y"])
            if y < 0:                           # off the top: show where it is
                pg.draw.polygon(s, (255, 255, 255), [(x, 0), (x - 5, 8), (x + 5, 8)])
            else:
                pg.draw.circle(s, (255, 255, 255), (x, y), 2)

    def draw_wind(self, x: int, y: int, wind: int):
        pg = self.pg
        self.text(f"Wind {abs(wind)}", (x, y), (255, 190, 90))
        if wind:
            sgn = 1 if wind > 0 else -1
            x0 = x + 125
            x1 = x0 + wind
            pg.draw.line(self.screen, (255, 190, 90), (x0, y + 8), (x1, y + 8), 3)
            pg.draw.polygon(self.screen, (255, 190, 90),
                            [(x1 + sgn * 7, y + 8), (x1, y + 3), (x1, y + 13)])

    def draw_hud(self):
        pg, s, net = self.pg, self.net.s, self.net
        bar = pg.Surface((W, 54), pg.SRCALPHA)
        bar.fill(HUD_BG)
        self.screen.blit(bar, (0, 0))
        turn = s["players"].get(s["turn"]) if s["turn"] else None
        if s["phase"] == "shot" and s["shot"]:
            turn = s["players"].get(s["shot"]["pid"])
        mine = self.my_turn()
        if turn:
            angle = self.angle if mine else turn["angle"]
            power = self.power if mine else turn["power"]
            wk = self.wk if mine else turn["wk"]
            color = PALETTE[turn["c"] % len(PALETTE)]
            shown = 180 - angle if angle > 90 else angle
            self.text(turn["name"][:14], (10, 6), color, self.big)
            self.text(f"Power {power:4.0f}", (200, 6))
            self.text(f"Angle {shown:3.0f}{'<' if angle > 90 else '>'}", (310, 6))
            count = "" if wk == "baby" else f" x{turn['inv'].get(wk, 0)}"
            self.text(f"{WEAPONS[wk][0]}{count}", (420, 6), (255, 240, 130))
            hp = int(turn["hp"])
            detail = f"Health {hp}  Shield {int(turn['shield'])}  ${turn['money']:,}"
            detail += f"   Parachutes {turn['inv'].get('para', 0)}  Batteries {turn['inv'].get('batt', 0)}"
            self.text(detail, (200, 30), TEXT_DIM, self.small)
        self.draw_wind(650, 6, s["wind"])
        self.text(f"Round {s['round']}/{s['rounds']}   Walls: {s['wall']}", (650, 30), TEXT_DIM, self.small)
        if s["phase"] == "aim":
            left = math.ceil(s["left"])
            self.text(f"{left}s", (W - 10, 6), (255, 110, 90) if left <= 10 else (255, 255, 255),
                      self.big, "topright")
        if mine:
            self.text("Left/Right aim  Up/Down power  Tab weapon  Space fire  S shield  B battery",
                      (W // 2, H - 4), (255, 255, 255), self.small, "midbottom")
            self.outlined("YOUR TURN", (W // 2, 74), (255, 255, 255), self.font)

    def draw_battle(self):
        s, net = self.net.s, self.net
        if self.scene_seed != s["seed"]:
            self.prepare_scene(s["seed"])
        self.update_ground()
        self.update_trails()
        self.screen.blit(self.sky, (0, 0))
        self.screen.blit(self.trails, (0, 0))
        self.screen.blit(self.ground, (0, 0))
        for pid, t in net.tanks_view().items():
            self.draw_tank(pid, t, pid == s["turn"] and s["phase"] == "aim")
        self.draw_effects()
        self.draw_hud()
        if s["msg"]:
            self.outlined(s["msg"], (W // 2, 104), (255, 255, 255), self.big)
        me = net.me()
        if s["phase"] in ("aim", "shot") and me and not me["alive"]:
            self.outlined("Spectating", (W // 2, H - 14), TEXT_DIM, self.font)

    def draw_panel(self, title: str):
        pg = self.pg
        self.screen.fill((14, 16, 40))
        for i in range(0, H, 3):
            pg.draw.line(self.screen, (10, 11, 30), (0, i), (W, i))
        self.text(title, (W // 2, 40), (255, 150, 60), self.huge, "center")

    def draw_roster(self, y: int, show_money: bool = False, x: int = W // 2 - 240):
        s = self.net.s
        for pid in sorted(s["order"], key=lambda q: -s["players"][q]["score"]) if show_money else s["order"]:
            p = s["players"][pid]
            color = PALETTE[p["c"] % len(PALETTE)]
            tag = "BOT" if p["bot"] else ("READY" if p["ready"] else "...")
            if pid == self.net.id:
                tag += "  (you)"
            if pid == self.net.host_id:
                tag += "  [host]"
            line = f"{p['name'][:16]:<18}{tag}"
            if show_money:
                line = f"{p['name'][:16]:<18}score {p['score']:>3}   kills {p['kills']:>3}   ${p['money']:>9,}"
            self.text(line, (x, y), color)
            y += 24

    def draw_lobby(self):
        s = self.net.s
        self.draw_panel("SCORCHED EARTH")
        self.text("the mother of all games, on your LAN", (W // 2, 74), TEXT_DIM, self.font, "center")
        self.draw_roster(130)
        self.text(f"Rounds: {s['rounds']}", (W // 2, H - 110), font=self.big, anchor="center")
        self.text("Enter ready    A / D add / remove bot    + / - rounds    Esc quit",
                  (W // 2, H - 70), TEXT_DIM, anchor="center")
        wait = "Everyone readies up to begin" if len(s["players"]) >= 2 else "Waiting for an opponent (or add a bot)"
        self.text(wait, (W // 2, H - 44), (255, 255, 255), anchor="center")

    def draw_shop(self):
        pg, s, me = self.pg, self.net.s, self.net.me()
        self.draw_panel("SHOP" if s["round"] == 0 else f"SHOP  -  next: round {s['round'] + 1}")
        if not me:
            self.text("Spectating until the next game", (W // 2, 200), anchor="center")
            return
        self.text(f"Cash ${me['money']:,}", (40, 76), (120, 255, 140), self.big)
        self.text(f"{math.ceil(s['left'])}s left", (W - 40, 76), TEXT_DIM, self.big, "topright")
        y0 = 118
        self.text(f"{'':<16}{'price':>8}{'pack':>6}{'owned':>7}", (70, y0 - 16), TEXT_DIM, self.small)
        for i, key in enumerate(SHOP):
            name, price, qty = shop_entry(key)
            y = y0 + i * 24
            selected = i == self.shop_cursor
            if selected:
                pg.draw.rect(self.screen, (50, 55, 110), (56, y - 3, 400, 23), border_radius=3)
            afford = me["money"] >= price
            color = (255, 255, 255) if afford else (120, 120, 135)
            if key in ITEMS:
                color = (150, 220, 255) if afford else color
            self.text(f"{name:<16}{price:>8,}{qty:>5}{me['inv'].get(key, 0):>6}", (70, y), color)
        key = SHOP[self.shop_cursor]
        x = 490
        self.text(shop_entry(key)[0], (x, y0), (255, 240, 130), self.big)
        if key in ITEMS:
            info = ITEMS[key][3]
        else:
            _, _, _, kind, radius, damage = WEAPONS[key]
            info = {"mirv": "splits into 5 warheads at its peak", "funky": "flings bomblets everywhere",
                    "napalm": "burning fuel that flows downhill", "roller": "rolls to the lowest point nearby",
                    "leap": "bounces, exploding 3 times", "riot": "clears earth, harmless to tanks",
                    "dirt": "buries the target area under dirt", "tracer": "harmless: shows your trajectory",
                    }.get(kind, f"blast radius {radius}, damage {damage}")
        self.text(info, (x, y0 + 34), TEXT_DIM)
        self.draw_roster(y0 + 90, True, x)
        status = "Waiting for other players..." if me["ready"] else "Up/Down select   Right buy   Left sell   Enter done"
        self.text(status, (W // 2, H - 22), (255, 255, 255), anchor="center")

    def draw_over(self):
        s = self.net.s
        self.draw_panel("WAR IS OVER")
        self.text(s["msg"], (W // 2, 100), (255, 240, 130), self.big, "center")
        self.draw_roster(160, True)
        self.text(f"Back to the lobby in {math.ceil(s['left'])}s", (W // 2, H - 40), TEXT_DIM, anchor="center")

    def draw(self):
        s = self.net.s
        if s is None:
            self.draw_panel("SCORCHED EARTH")
            self.text("Looking for a game on the LAN...", (W // 2, H // 2), anchor="center")
        elif s["phase"] == "lobby":
            self.draw_lobby()
        elif s["phase"] == "shop":
            self.draw_shop()
        elif s["phase"] == "over":
            self.draw_over()
        else:
            self.draw_battle()


def main():
    ap = argparse.ArgumentParser(description="Networked Scorched Earth (pygame-ce)")
    try:
        default_name = getpass.getuser()
    except Exception:
        default_name = f"player-{random.randint(100, 999)}"
    ap.add_argument("--name", default=default_name)
    ap.add_argument("--rounds", type=int, default=5, help="rounds per game, if you end up hosting")
    ap.add_argument("--bots", type=int, default=0, help="bots to add, if you end up hosting")
    args = ap.parse_args()
    Game(args.name, args.rounds, args.bots).run()


if __name__ == "__main__":
    main()
