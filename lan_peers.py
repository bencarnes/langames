"""
lan_peers.py - zero-config LAN peer discovery + messaging (stdlib only).

Every running instance:
  1. Announces itself on a UDP multicast group once per second ("beacon").
  2. Listens on that group to learn about other instances.
  3. Owns a private UDP socket for actual game messages to/from peers.
  4. Drops peers it hasn't heard a beacon from in PEER_TIMEOUT seconds.

Networking runs on background threads; everything the game needs is pushed
onto a queue that you drain once per frame with node.poll(). That keeps your
game loop single-threaded and avoids locking in game code.

Run this file directly for a demo:  python lan_peers.py --name alice
"""

from __future__ import annotations

import json
import queue
import socket
import struct
import threading
import time
import uuid
from dataclasses import dataclass, field

# Change APP_ID per game so different games on the same LAN ignore each other.
APP_ID = "my-game-v1"
MCAST_GROUP = "239.255.42.99"   # administratively-scoped multicast (stays on LAN)
MCAST_PORT = 50999
BEACON_INTERVAL = 1.0
PEER_TIMEOUT = 4.0
MAX_PACKET = 65507


@dataclass
class Peer:
    id: str
    name: str
    addr: tuple[str, int]        # where to send game messages
    last_seen: float = field(default_factory=time.monotonic)


@dataclass
class Event:
    kind: str                    # "joined" | "left" | "message"
    peer: Peer
    data: dict | None = None


class LanNode:
    def __init__(self, name: str, app_id: str = APP_ID):
        self.id = uuid.uuid4().hex
        self.name = name
        self.app_id = app_id
        self.peers: dict[str, Peer] = {}
        self._events: queue.Queue[Event] = queue.Queue()
        self._lock = threading.Lock()
        self._running = False

        # Game-message socket: bound to an OS-chosen port on all interfaces.
        self._data_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._data_sock.bind(("", 0))
        self._data_sock.settimeout(0.5)
        self.port = self._data_sock.getsockname()[1]

        # Discovery socket: many instances (even on one machine) share the port.
        self._disc_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        self._disc_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if hasattr(socket, "SO_REUSEPORT"):          # macOS/BSD/Linux
            try:
                self._disc_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
            except OSError:
                pass
        self._disc_sock.bind(("", MCAST_PORT))
        mreq = struct.pack("4s4s", socket.inet_aton(MCAST_GROUP), socket.inet_aton("0.0.0.0"))
        self._disc_sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
        self._disc_sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
        self._disc_sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_LOOP, 1)
        self._disc_sock.settimeout(0.5)

    # ---------------------------------------------------------------- public

    def start(self) -> "LanNode":
        self._running = True
        for target in (self._beacon_loop, self._discovery_loop, self._data_loop, self._reaper_loop):
            threading.Thread(target=target, daemon=True).start()
        return self

    def stop(self) -> None:
        if not self._running:
            return
        self._running = False
        self._send_beacon(leaving=True)       # let peers drop us immediately
        time.sleep(0.6)                       # let threads see the flag
        self._data_sock.close()
        self._disc_sock.close()

    def poll(self) -> list[Event]:
        """Drain all pending events. Call once per game frame."""
        out = []
        while True:
            try:
                out.append(self._events.get_nowait())
            except queue.Empty:
                return out

    def send(self, peer_id: str, data: dict) -> None:
        with self._lock:
            peer = self.peers.get(peer_id)
        if peer:
            self._send_to(peer.addr, data)

    def broadcast(self, data: dict) -> None:
        with self._lock:
            addrs = [p.addr for p in self.peers.values()]
        for addr in addrs:
            self._send_to(addr, data)

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.stop()

    # -------------------------------------------------------------- internals

    def _send_to(self, addr, data: dict) -> None:
        packet = json.dumps({"from": self.id, "d": data}).encode()
        if len(packet) > MAX_PACKET:
            raise ValueError("message too large for one UDP packet")
        try:
            self._data_sock.sendto(packet, addr)
        except OSError:
            pass

    def _send_beacon(self, leaving: bool = False) -> None:
        msg = json.dumps({
            "app": self.app_id, "id": self.id, "name": self.name,
            "port": self.port, "bye": leaving,
        }).encode()
        try:
            self._disc_sock.sendto(msg, (MCAST_GROUP, MCAST_PORT))
        except OSError:
            pass

    def _beacon_loop(self) -> None:
        while self._running:
            self._send_beacon()
            time.sleep(BEACON_INTERVAL)

    def _discovery_loop(self) -> None:
        while self._running:
            try:
                raw, (ip, _) = self._disc_sock.recvfrom(4096)
                msg = json.loads(raw)
            except (socket.timeout, OSError, ValueError):
                continue
            if msg.get("app") != self.app_id or msg.get("id") == self.id:
                continue

            pid = msg["id"]
            if msg.get("bye"):
                self._remove_peer(pid)
                continue

            with self._lock:
                peer = self.peers.get(pid)
                if peer:
                    peer.last_seen = time.monotonic()
                    continue
                peer = Peer(pid, msg.get("name", "?"), (ip, int(msg["port"])))
                self.peers[pid] = peer
            self._events.put(Event("joined", peer))
            # Reply right away so the newcomer learns about us without waiting.
            self._send_beacon()

    def _data_loop(self) -> None:
        while self._running:
            try:
                raw, _ = self._data_sock.recvfrom(MAX_PACKET)
                msg = json.loads(raw)
            except (socket.timeout, OSError, ValueError):
                continue
            with self._lock:
                peer = self.peers.get(msg.get("from"))
            if peer:                          # ignore strangers
                self._events.put(Event("message", peer, msg.get("d")))

    def _reaper_loop(self) -> None:
        while self._running:
            now = time.monotonic()
            with self._lock:
                stale = [pid for pid, p in self.peers.items() if now - p.last_seen > PEER_TIMEOUT]
            for pid in stale:
                self._remove_peer(pid)
            time.sleep(0.5)

    def _remove_peer(self, pid: str) -> None:
        with self._lock:
            peer = self.peers.pop(pid, None)
        if peer:
            self._events.put(Event("left", peer))


# -------------------------------------------------------------------- demo

def demo():

    import argparse
    import random

    ap = argparse.ArgumentParser(description="LAN peer discovery demo")
    ap.add_argument("--name", default=f"player-{random.randint(100, 999)}")
    ap.add_argument("--seconds", type=float, default=0, help="auto-exit after N seconds (0 = run until Ctrl+C)")
    args = ap.parse_args()

    with LanNode(args.name) as node:
        print(f"[{node.name}] listening for game data on port {node.port}")
        start = last_ping = time.monotonic()
        try:
            while not args.seconds or time.monotonic() - start < args.seconds:
                for ev in node.poll():
                    if ev.kind == "joined":
                        print(f"[{node.name}] + {ev.peer.name} joined from {ev.peer.addr}")
                        node.send(ev.peer.id, {"type": "hello", "text": f"hi from {node.name}"})
                    elif ev.kind == "left":
                        print(f"[{node.name}] - {ev.peer.name} left")
                    elif ev.kind == "message":
                        print(f"[{node.name}] {ev.peer.name}: {ev.data}")

                if time.monotonic() - last_ping > 3:      # pretend game-state tick
                    node.broadcast({"type": "pos", "x": random.randint(0, 100), "y": random.randint(0, 100)})
                    last_ping = time.monotonic()

                time.sleep(1 / 60)                         # ~60 FPS game loop
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    import sys

    # input() blocks, so read the keyboard on a thread and hand lines to the
    # game loop through a queue (same pattern LanNode uses for its events).
    typed: queue.Queue[str] = queue.Queue()

    def _read_keyboard() -> None:
        for line in sys.stdin:
            typed.put(line.rstrip("\n"))

    threading.Thread(target=_read_keyboard, daemon=True).start()

    with LanNode("Bob") as node:
        try:
            while True:
                for ev in node.poll():
                    if ev.kind == "joined":
                        print(f"[{node.name}] + {ev.peer.name} joined from {ev.peer.addr}")
                        node.send(ev.peer.id, {"type": "hello", "text": f"hi from {node.name}"})
                    elif ev.kind == "left":
                        print(f"[{node.name}] - {ev.peer.name} left")
                    elif ev.kind == "message":
                        print(f"[{node.name}] {ev.peer.name}: {ev.data}")

                # Broadcast any lines typed since the last frame.
                while True:
                    try:
                        text = typed.get_nowait()
                    except queue.Empty:
                        break
                    if text:
                        node.broadcast({"type": "chat", "text": text})

                time.sleep(1 / 60)                         # ~60 FPS game loop
        except KeyboardInterrupt:
            pass