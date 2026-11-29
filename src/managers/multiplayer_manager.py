"""Multiplayer lobbies over Supabase Realtime (broadcast + presence, no tables).

The host's client is the authority: it owns the player list, the mode and the matches,
and publishes them as ``lobby_state``. Every client reports its own moves, time and
ping. Everything here runs on the main thread: ``poll()`` drains the socket's queue
and returns UI events for the game and the menu:
    ("banner", text)          short toast
    ("popup", title, body)    notice the player must dismiss
    ("start_match", match)    a match starts now
    ("resume_match", data)    back in a running match: {"match", "moves", "time", "status", "seq"}
    ("end_match", data)       the match ended: {"reason", "standings"}
    ("became_host",)          this client took over the lobby because the host left
    ("left",)                 this client is no longer in a lobby
Chat messages are kept in ``chat`` while in the lobby.
"""
import random
import time

from src.managers.realtime_client import RealtimeClient
from src.rubiks_cube import RubiksCube

MAX_PLAYERS = 8
MODES = ["easy", "medium", "hard", "limited_time", "limited_moves"]
SORTS = [(None, "Default order"), ("players_desc", "Most players"), ("players_asc", "Fewest players"),
         ("ping_asc", "Lowest ping"), ("ping_desc", "Highest ping")]
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O or 1/I
CODE_LENGTH = 6
JOIN_TIMEOUT = 8.0       # seconds to hear from the host after asking to join
DROP_GRACE = 15.0        # seconds a dropped player keeps their place
UPDATE_INTERVAL = 0.25   # most frequent stats update (on a move or status change)
KEEPALIVE = 5.0          # stats (and ping) are resent at least this often
POOR_WARNING_AFTER = 5.0 # seconds of poor quality before the warning banner
CHAT_MAX_LENGTH = 120    # characters per chat message
CHAT_HISTORY = 50        # messages kept
CHAT_RATE = 5            # messages a player can send...
CHAT_WINDOW = 5.0        # ...in this many seconds, like Discord's rate limit
CHAT_JITTER = 1.0        # receivers allow this much bunching from network delays
NAME_MAX = 20            # characters of a player name (as in the profile)
MAX_SEQ = 5000           # moves in a player's move list
MAX_SCRAMBLE = 200       # moves in a match scramble
MAX_TPS = 20             # faster solves are not believed (the record is about 15 turns per second)
# Every quarter turn a 3x3 match records: faces, inner layers from a face ("2R") and slices
VALID_MOVES = ({f"{d}{f}{p}" for d in ("", "2") for f in "RLUDFB" for p in ("", "'")}
               | {f"{s}{p}" for s in "MES" for p in ("", "'")})
STATUSES = ("waiting", "solving", "solved", "failed", "left")
LISTING_CHANNEL = "lobbies"  # public lobbies announce themselves here with presence
LOBBY_NAME_MAX = 24
# Lobby names are shown to strangers, so they are limited to letters (Latin, with accents), digits and a
# few marks: no control, invisible, right-to-left or combining characters, and nothing that could mean
# anything outside the text it is
LOBBY_NAME_CHARS = "".join(chr(c) for c in range(0x250) if chr(c).isalpha() or chr(c).isdecimal()) + " -_.'!&+#?"
_LOBBY_NAME_SET = frozenset(LOBBY_NAME_CHARS)
MAX_LISTING_KEYS = 300   # presence entries read from the discovery channel
MAX_LISTED = 100         # public lobbies kept
LISTING_SETTLE = 2.0     # seconds after joining the discovery channel before an empty list is believed


def quality(status, latency_ms, loss):
    """Connection quality: good, fair, poor or offline."""
    if status != "connected":
        return "offline"
    if latency_ms is None:
        return "fair"  # no sample yet
    if loss or latency_ms > 250:
        return "poor"
    return "good" if latency_ms < 120 else "fair"


def clean_chat(text):
    """A chat message on one line, without control characters, at most CHAT_MAX_LENGTH long."""
    if not isinstance(text, str):
        return ""
    text = text[:CHAT_MAX_LENGTH * 4]  # a huge message is cut before any work on it
    text = "".join(ch if ch.isprintable() or ch in "‍️" else " " for ch in text)
    return " ".join(text.split())[:CHAT_MAX_LENGTH]


def clean_lobby_name(text):
    """A lobby name on one line made only of LOBBY_NAME_CHARS, at most LOBBY_NAME_MAX long and with at
    least one letter or digit; anything else is dropped. Empty if nothing usable is left."""
    if not isinstance(text, str):
        return ""
    text = "".join(ch for ch in text[:LOBBY_NAME_MAX * 4] if ch in _LOBBY_NAME_SET)  # cut before any work
    text = " ".join(text.split())[:LOBBY_NAME_MAX].strip()
    return text if any(ch.isalnum() for ch in text) else ""


# ---------------------------------------------------------------- checks of incoming data
# Anyone in the channel can send anything: every field is checked before it is used, and a
# message with a field that does not check out is ignored.
def _number(value, low, high, default=None):
    """A number clamped to [low, high], or ``default`` if it is not a number."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:  # (NaN)
        return default
    return min(max(value, low), high)


def _int(value, low, high, default=None):
    value = _number(value, low, high)
    return default if value is None else int(value)


def _name(value):
    return clean_chat(value)[:NAME_MAX] or "Player"


def _id(value):
    return value if isinstance(value, str) and 0 < len(value) <= 64 else None


def _status(value, allowed=STATUSES):
    return value if isinstance(value, str) and value in allowed else None


def _moves(value, limit):
    """A list of valid move names, or None."""
    if not isinstance(value, list) or len(value) > limit:
        return None
    if not all(isinstance(m, str) and m in VALID_MOVES for m in value):
        return None
    return list(value)


def _clean_match(value):
    if not isinstance(value, dict):
        return None
    scramble = _moves(value.get("scramble"), MAX_SCRAMBLE)
    match_id = value.get("id")
    if (scramble is None or not isinstance(match_id, str) or not 0 < len(match_id) <= 32
            or _status(value.get("mode"), MODES) is None):
        return None
    return {"id": match_id, "mode": value["mode"], "time_limit": _int(value.get("time_limit"), 1, 3600),
            "move_limit": _int(value.get("move_limit"), 1, 1000), "scramble": scramble}


def _clean_players(value):
    """A player list (lobby state or standings), or None if any entry is broken."""
    if not isinstance(value, list) or len(value) > MAX_PLAYERS:
        return None
    players = []
    for entry in value:
        if not isinstance(entry, dict) or _id(entry.get("id")) is None:
            return None
        players.append({"id": entry["id"], "name": _name(entry.get("name")),
                        "moves": _int(entry.get("moves"), 0, MAX_SEQ, 0),
                        "time": float(_number(entry.get("time"), 0, 86400, 0)),
                        "status": _status(entry.get("status")) or "waiting",
                        "ping": _int(entry.get("ping"), 0, 99999), "seq": _moves(entry.get("seq"), MAX_SEQ) or []})
    return players


def _clean_listing(meta):
    """A public lobby announced on the discovery channel, or None if any field does not check out."""
    lobby = meta.get("lobby") if isinstance(meta, dict) else None
    if not isinstance(lobby, dict):
        return None
    code, name = lobby.get("code"), clean_lobby_name(lobby.get("name"))
    state, players = _status(lobby.get("state"), ("lobby", "match")), _int(lobby.get("players"), 1, MAX_PLAYERS)
    if (not isinstance(code, str) or len(code) != CODE_LENGTH or any(ch not in CODE_ALPHABET for ch in code)
            or not name or state is None or players is None):
        return None
    return {"code": code, "name": name, "host": _name(lobby.get("host")), "players": players, "state": state,
            "mode": _status(lobby.get("mode"), MODES) or "medium", "ping": _int(lobby.get("ping"), 0, 99999)}


def _read_presence(entries):
    """{key: {ref: meta}} from a presence payload; anything malformed is skipped."""
    found = {}
    if not isinstance(entries, dict):
        return found
    for key, entry in list(entries.items())[:MAX_LISTING_KEYS]:
        metas = entry.get("metas") if isinstance(entry, dict) else None
        if not isinstance(key, str) or not isinstance(metas, list):
            continue
        found[key] = {(m["phx_ref"] if isinstance(m.get("phx_ref"), str) else f"#{i}"): m
                      for i, m in enumerate(metas[:5]) if isinstance(m, dict)}
    return found


class LobbyBrowser:
    """The public lobbies currently open. Public hosts track presence on the shared ``lobbies``
    channel; this reads that presence while the browser page is open. Runs on the main thread."""

    def __init__(self):
        self.client = None
        self.loaded = False       # the list is complete enough to show (also when it is empty)
        self.failed = False
        self.lobbies = []         # sorted: joinable lobbies first
        self._metas = {}          # presence key -> {ref: meta}
        self._joined_at = None
        self._user_id = None

    @property
    def active(self):
        return self.client is not None

    @property
    def offline(self):
        return self.failed or (self.client is not None and self.client.status == "offline")

    def open(self, user_id):
        self.close()
        self._user_id = user_id
        self.client = RealtimeClient(LISTING_CHANNEL, f"browser-{user_id}")  # watches, never tracks
        self.client.start()

    def close(self):
        if self.client:
            self.client.stop()
        self.client = None
        self.loaded = self.failed = False
        self.lobbies = []
        self._metas = {}
        self._joined_at = None

    def refresh(self):
        if self.client:
            self.open(self._user_id)

    def poll(self):
        if not self.client:
            return
        changed = False
        while True:
            try:
                kind, data = self.client.events.get_nowait()
            except Exception:
                break
            if kind == "joined":
                self._joined_at = time.time()
            elif kind == "join_error":
                self.failed = True
            elif kind == "presence_state":
                self._metas = _read_presence(data)
                self.loaded = changed = True
            elif kind == "presence_diff" and isinstance(data, dict):
                for key, refs in _read_presence(data.get("joins")).items():
                    if key in self._metas or len(self._metas) < MAX_LISTING_KEYS:
                        self._metas.setdefault(key, {}).update(refs)
                for key, refs in _read_presence(data.get("leaves")).items():
                    left = self._metas.get(key)
                    if left is not None:
                        for ref in refs:
                            left.pop(ref, None)
                        if not left:
                            del self._metas[key]
                changed = True
        if not self.loaded and self._joined_at and time.time() - self._joined_at > LISTING_SETTLE:
            self.loaded = changed = True  # a channel without lobbies may send no state
        if changed:
            self._rebuild()

    def _rebuild(self):
        found = {}
        for metas in self._metas.values():
            listing = next((l for l in map(_clean_listing, reversed(list(metas.values()))) if l), None)
            if listing and listing["code"] not in found:
                found[listing["code"]] = listing
        self.lobbies = sorted(found.values(), key=lambda l: (l["players"] >= MAX_PLAYERS, l["state"] == "match",
                                                             l["name"].lower(), l["code"]))[:MAX_LISTED]

    def search(self, query, mode=None, sort=None):
        """Lobbies whose name contains the text (ignoring case) and that play ``mode`` when one is given.
        ``sort`` is one of ``SORTS`` (players or ping, either direction); None keeps the default order."""
        query = query.strip().lower()[:LOBBY_NAME_MAX]
        found = [l for l in self.lobbies if query in l["name"].lower() and (mode is None or l["mode"] == mode)]
        if sort in ("players_desc", "players_asc"):
            found.sort(key=lambda l: l["players"], reverse=sort == "players_desc")
        elif sort in ("ping_asc", "ping_desc"):
            known = sorted((l for l in found if l["ping"] is not None), key=lambda l: l["ping"],
                           reverse=sort == "ping_desc")
            found = known + [l for l in found if l["ping"] is None]  # unknown ping always last
        return found

    def signature(self):
        return (self.loaded, self.offline, tuple((l["code"], l["name"], l["host"], l["players"], l["state"],
                                                 l["mode"], l["ping"]) for l in self.lobbies))


class MultiplayerManager:
    def __init__(self, user_manager):
        self.user_manager = user_manager
        self.browser = LobbyBrowser()
        self._reset()

    def _reset(self):
        if getattr(self, "_listing", None):
            self._listing.stop()
        self._listing = None       # this client's announcement of a public lobby it hosts
        self._listing_meta = None
        self.name = ""             # lobby name, chosen by the host
        self.public = False        # listed for anyone to join, or joinable only with the code
        self.client = None
        self.code = None
        self.phase = None          # None | joining | waiting | lobby | match
        self.host_id = None
        self.mode = "medium"
        self.time_limit = 120
        self.move_limit = 25
        self.players = {}          # id -> player dict, in join order
        self.presence = set()      # ids with at least one live connection in the channel
        self._presence_refs = {}   # id -> refs of that player's connections
        self._presence_synced = False  # the channel's presence snapshot arrived on this connection
        self.banned = set()
        self.pending = {}          # id -> name, waiting for the running match to end (host only)
        self.match = None
        self._match_started_at = None  # local time the match started (unknown after a rejoin)
        self.last_standings = None
        self.chat = []             # {"id", "name", "text", "at"}, oldest first
        self._chat_times = {}      # id -> times of that player's recent messages (rate limit)
        self._events = []
        self._join_started = 0.0
        self._rejoined_at = 0.0
        self._last_sent = 0.0
        self._last_sent_stats = None
        self._poor_since = None
        self._poor_warned = False

    # ------------------------------------------------------------ identity
    @property
    def user_id(self):
        return self.user_manager.get_user_id()

    def _name(self):
        return self.user_manager.get_username() or "Player"

    def is_active(self):
        return self.phase is not None

    def in_lobby(self):
        return self.phase in ("lobby", "match")

    def in_match(self):
        return self.phase == "match"

    def is_host(self):
        return self.host_id == self.user_id and self.in_lobby()

    def connection_quality(self):
        if not self.client:
            return "offline"
        return quality(self.client.status, self.client.latency_ms, self.client.loss)

    def latency_ms(self):
        return self.client.latency_ms if self.client else None

    def player_list(self):
        return list(self.players.values())

    def connected_count(self):
        return sum(1 for p in self.players.values() if p["connected"])

    # ------------------------------------------------------------ lobby lifecycle
    def host(self, name="", public=False):
        self.browser.close()
        self._open(self._new_code())
        self.phase = "joining"
        self.host_id = self.user_id
        self.name = clean_lobby_name(name) or clean_lobby_name(f"{self._name()}'s lobby") or "Lobby"
        self.public = bool(public)
        self._add_player(self.user_id, self._name())

    def join(self, code):
        self.browser.close()
        self._open(code.strip().upper())
        self.phase = "joining"

    def _open(self, code):
        self.leave(silent=True)
        self.code = code
        self.client = RealtimeClient(f"lobby:{code}", self.user_id)
        self.client.track({"name": self._name()})
        self.client.start()
        self._join_started = time.time()

    def leave(self, silent=False):
        """Leave the lobby. A host passes the lobby to the guest who joined first."""
        if self.client:
            if self.is_host():
                successor = self._successor(exclude=self.user_id)
                if successor:
                    self._send("host_transfer", new_host=successor, reason="left")
            if self.in_match():
                self._send_stats()  # the host keeps this progress in case we come back
            if self.in_lobby():
                self._send("leave")
            self.client.stop()
        was_active = self.is_active()
        self._reset()
        if was_active and not silent:
            self._events.append(("left",))

    def _new_code(self):
        return "".join(random.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))

    # ------------------------------------------------------------ host actions
    def set_mode(self, mode, time_limit=None, move_limit=None):
        if not self.is_host() or self.in_match() or mode not in MODES:
            return
        self.mode = mode
        if time_limit:
            self.time_limit = time_limit
        if move_limit:
            self.move_limit = move_limit
        self._publish()

    def kick(self, player_id):
        if not self.is_host() or player_id == self.user_id or player_id not in self.players:
            return
        name = self.players[player_id]["name"]
        self.banned.add(player_id)
        self._send("kick", target=player_id)
        self._remove_player(player_id)
        self._events.append(("banner", f"{name} was removed from the lobby"))
        self._publish()
        self._check_match_end()

    def give_host(self, player_id):
        if not self.is_host() or player_id == self.user_id or player_id not in self.players:
            return
        self._send("host_transfer", new_host=player_id, reason="given")
        self.host_id = player_id
        self._events.append(("banner", f"{self.players[player_id]['name']} is now the host"))

    def can_start(self):
        return self.is_host() and self.phase == "lobby" and self.connected_count() >= 2

    def start_match(self, scramble):
        if not self.can_start():
            return
        match = {"id": f"{int(time.time() * 1000)}", "mode": self.mode, "time_limit": self.time_limit,
                 "move_limit": self.move_limit, "scramble": list(scramble)}
        self._send("match_start", **match)
        self._begin_match(match)
        self._publish()

    def end_match(self):
        """Host: stop the match for everyone and go back to the lobby."""
        if self.is_host() and self.in_match():
            self._finish_match("ended_by_host")

    # ------------------------------------------------------------ chat
    def chat_wait(self):
        """Seconds until the local player may send again (0: now)."""
        times = self._recent_chat(self.user_id, CHAT_WINDOW)
        return 0.0 if len(times) < CHAT_RATE else times[0] + CHAT_WINDOW - time.time()

    def send_chat(self, text):
        text = clean_chat(text)
        if not text or not self.in_lobby() or self.chat_wait() > 0:
            return
        self._chat_times[self.user_id].append(time.time())
        self._send("chat", text=text)
        self._add_chat(self.user_id, self._name(), text)

    def _recent_chat(self, pid, window):
        now = time.time()
        times = [t for t in self._chat_times.get(pid, []) if now - t < window]
        self._chat_times[pid] = times
        return times

    def _add_chat(self, pid, name, text):
        self.chat.append({"id": pid, "name": name, "text": text, "at": time.time()})
        del self.chat[:-CHAT_HISTORY]

    # ------------------------------------------------------------ local progress
    def report_progress(self, moves, elapsed, status, seq):
        """The local player's stats during a match; status is solving, solved or failed.
        ``seq`` is every move made since the scramble: with it a player who leaves and comes
        back gets the same cube again."""
        me = self.players.get(self.user_id)
        if not me or not self.in_match():
            return
        me.update(moves=moves, time=round(elapsed, 2), status=status, seq=list(seq))
        # Only moves and status trigger an update: the others run the clock on from the last one
        stats = (moves, status, len(seq))
        now = time.time()
        final = status != "solving"
        if final and self._last_sent_stats and self._last_sent_stats[1] == status:
            return  # already reported
        if final or (stats != self._last_sent_stats and now - self._last_sent >= UPDATE_INTERVAL):
            self._send_stats()
        if final:
            self._check_match_end()

    def _send_stats(self):
        me = self.players.get(self.user_id)
        if not me:
            return
        ping = self.client.latency_ms if self.client else None
        me["ping"] = ping
        self._send("player_update", match_id=self.match["id"] if self.match else None,
                   moves=me["moves"], time=me["time"], status=me["status"], seq=me["seq"],
                   ping=None if ping is None else int(ping))
        self._last_sent = time.time()
        self._last_sent_stats = (me["moves"], me["status"], len(me["seq"]))

    # ------------------------------------------------------------ polling
    def poll(self):
        """Process network events and timers. Returns the UI events since the last call."""
        if self.client:
            while True:
                try:
                    kind, data = self.client.events.get_nowait()
                except Exception:
                    break
                self._handle(kind, data)
                if not self.client:
                    break
        if self.client:
            self._tick()
        events, self._events = self._events, []
        return events

    def _tick(self):
        now = time.time()
        if self.phase == "joining" and now - self._join_started > JOIN_TIMEOUT:
            connected = self.client.status == "connected"
            self.leave(silent=True)
            if connected:
                self._events.append(("popup", "Lobby not found",
                                     "No lobby answered with that code. Check the code and try again."))
            else:
                self._events.append(("popup", "Could not connect",
                                     "The multiplayer server could not be reached. Check your connection."))
            self._events.append(("left",))
            return
        self._sync_listing()
        if not self.in_lobby():
            return

        # Players who dropped and did not come back in time
        for pid, p in list(self.players.items()):
            if (p["connected"] or p["status"] == "left" or now - p["dropped_at"] < DROP_GRACE
                    or pid == self.user_id):
                continue
            if pid == self.host_id:
                self._host_lost(pid)
            elif self.is_host():
                self._events.append(("banner", f"{p['name']} left the lobby"))
                self._drop_player(pid)
                self._publish()
                self._check_match_end()

        # Keepalive: ping and stats every few seconds
        if now - self._last_sent >= KEEPALIVE and self.client.status == "connected":
            self._send_stats()

        # Unstable connection warning
        if self.connection_quality() == "poor":
            self._poor_since = self._poor_since or now
            if not self._poor_warned and now - self._poor_since >= POOR_WARNING_AFTER:
                self._poor_warned = True
                self._events.append(("banner", "Unstable connection"))
        else:
            self._poor_since = None
            self._poor_warned = False

    def _sync_listing(self):
        """The host of a public lobby announces it on the discovery channel and keeps the player count and
        state up to date; a guest, a private lobby or leaving the host role withdraws the announcement."""
        meta = None
        if self.is_host() and self.public and self.name:
            ping = self.latency_ms()
            meta = {"lobby": {"code": self.code, "name": self.name, "host": self._name(), "max": MAX_PLAYERS,
                              "players": max(1, self.connected_count()),
                              "state": "match" if self.in_match() else "lobby", "mode": self.mode,
                              "ping": None if ping is None else int(round(ping, -1))}}  # in steps of 10 ms
        listing = self._listing
        if listing and (meta is None or listing.status == "offline"):
            listing.stop()
            listing = self._listing = self._listing_meta = None
        if meta is None:
            return
        if listing is None:
            listing = self._listing = RealtimeClient(LISTING_CHANNEL, self.user_id)
            listing.start()
        while True:  # the other lobbies' announcements are not needed here
            try:
                listing.events.get_nowait()
            except Exception:
                break
        if meta != self._listing_meta:
            self._listing_meta = meta
            listing.track(meta)

    def _host_lost(self, old_host):
        """The host dropped for good: the guest who joined first takes over."""
        name = self.players[old_host]["name"]
        successor = self._successor(exclude=old_host)
        self._drop_player(old_host)
        self.host_id = successor
        if successor == self.user_id:
            self._events.append(("banner", f"{name} left. You are now the host"))
            self._events.append(("became_host",))
            self._publish()
            self._check_match_end()
        elif successor:
            self._events.append(("banner", f"{name} left. {self.players[successor]['name']} is now the host"))

    def _successor(self, exclude):
        for pid, p in self.players.items():
            if pid != exclude and p["connected"]:
                return pid
        return None

    # ------------------------------------------------------------ incoming
    def _handle(self, kind, data):
        if kind == "status":
            self._on_status(data)
        elif kind == "joined":
            if self.phase == "joining" and self.host_id == self.user_id:
                # Hosting: the lobby exists as soon as the channel is joined
                self.phase = "lobby"
                self._publish()
            else:
                # Joining, or rejoining after a reconnect
                if self.in_lobby():
                    self._rejoined_at = time.time()
                self._send("join_request", name=self._name())
        elif kind == "join_error":
            self.leave(silent=True)
            self._events.append(("popup", "Could not connect", "The multiplayer server refused the connection."))
            self._events.append(("left",))
        elif kind == "presence_state":
            self._presence_refs = {key: self._refs(entry) for key, entry in data.items()}
            self._presence_synced = True
            self._on_presence()
        elif kind == "presence_diff":
            # A player is online while any of their connections is: a rejoin's new connection can
            # arrive before the leave of the old one
            for key, entry in (data.get("joins") or {}).items():
                self._presence_refs.setdefault(key, set()).update(self._refs(entry))
            for key, entry in (data.get("leaves") or {}).items():
                self._presence_refs.get(key, set()).difference_update(self._refs(entry))
            self._on_presence()
        elif kind == "broadcast":
            event, payload = data
            if not isinstance(payload, dict):
                return  # malformed: anyone in the channel can send anything
            sender = _id(payload.get("from"))
            if sender and sender != self.user_id:
                self._on_broadcast(event, sender, payload)

    def _on_status(self, status):
        if status != "connected":
            self._presence_synced = False  # the next connection sends a new presence snapshot
        if status == "reconnecting" and self.in_lobby():
            self._events.append(("banner", "Connection lost. Reconnecting"))
        elif status == "connected" and self.in_lobby():
            self._events.append(("banner", "Reconnected"))
        elif status == "offline":
            was_in_lobby = self.in_lobby()
            self.leave(silent=True)
            if was_in_lobby:
                self._events.append(("popup", "Disconnected", "You lost the connection to the lobby."))
                self._events.append(("left",))

    @staticmethod
    def _refs(entry):
        return {meta.get("phx_ref") for meta in (entry or {}).get("metas", [])}

    def _on_presence(self):
        """Mark players connected or dropped from the channel's presence list."""
        self.presence = {key for key, refs in self._presence_refs.items() if refs}
        if not self.client or self.client.status != "connected" or not self._presence_synced:
            return  # our own view of presence is stale while we are offline or not synced yet
        now = time.time()
        for pid, p in self.players.items():
            if pid == self.user_id:
                continue
            online = pid in self.presence
            if online and not p["connected"]:
                p["connected"] = True
                if p.pop("drop_announced", False):
                    self._events.append(("banner", f"{p['name']} reconnected"))
            elif not online and p["connected"]:
                p["connected"] = False
                p["dropped_at"] = now
                p["drop_announced"] = True
                self._events.append(("banner", f"{p['name']} lost connection"))

    def _on_broadcast(self, event, sender, payload):
        host_msg = sender == self.host_id

        if event == "join_request" and self.is_host():
            self._on_join_request(sender, _name(payload.get("name")))
        elif event == "lobby_state":
            # From the host, or from a guest that took over after the host dropped
            host_gone = self.host_id not in self.players or not self.players[self.host_id]["connected"]
            # Right after we reconnect, the lobby may have a new host (we were away past the grace time)
            rejoined = time.time() - self._rejoined_at < JOIN_TIMEOUT
            if payload.get("host_id") == sender and (host_msg or host_gone or rejoined or self.phase == "joining"):
                self._apply_state(payload)
        elif event == "join_rejected" and payload.get("target") == self.user_id:
            self._on_rejected(payload.get("reason"))
        elif event == "kick" and host_msg:
            target = _id(payload.get("target"))
            if target == self.user_id:
                self.leave(silent=True)
                self._events.append(("popup", "Removed from lobby", "The host removed you from the lobby."))
                self._events.append(("left",))
            elif target in self.players:
                self._events.append(("banner", f"{self.players[target]['name']} was removed from the lobby"))
                self._remove_player(target)
        elif event == "host_transfer" and host_msg:
            new_host = _id(payload.get("new_host"))
            if new_host not in self.players:
                return
            old_name = self.players[sender]["name"] if sender in self.players else "The host"
            self.host_id = new_host
            if new_host == self.user_id:
                text = (f"{old_name} left. You are now the host" if payload.get("reason") == "left"
                        else "You are now the host")
                self._events.append(("banner", text))
                if payload.get("reason") == "left":
                    self._events.append(("became_host",))
                self._publish()
            else:
                self._events.append(("banner", f"{self.players[new_host]['name']} is now the host"))
        elif event == "leave":
            if sender in self.players:
                self._events.append(("banner", f"{self.players[sender]['name']} left the lobby"))
                self._drop_player(sender)
                if self.is_host():
                    self._publish()
                    self._check_match_end()
        elif event == "chat" and sender in self.players:
            text = clean_chat(payload.get("text"))
            # The same limit for everyone: a modified client that ignores it is cut off here
            times = self._recent_chat(sender, CHAT_WINDOW - CHAT_JITTER)
            if text and len(times) < CHAT_RATE:
                times.append(time.time())
                self._add_chat(sender, self.players[sender]["name"], text)
        elif event == "match_start" and host_msg:
            match = _clean_match(payload)
            if match:
                self._begin_match(match)
        elif event == "player_update":
            p = self.players.get(sender)
            if p is None:
                return
            p["ping"] = _int(payload.get("ping"), 0, 99999)
            if self.match and payload.get("match_id") == self.match["id"]:
                self._on_player_update(p, payload)
        elif event == "match_resume" and host_msg and payload.get("target") == self.user_id:
            match = _clean_match(payload.get("match"))
            seq = _moves(payload.get("seq"), MAX_SEQ)
            status = _status(payload.get("status"), ("solving", "solved", "failed"))
            if match and seq is not None and status:
                self._on_resume({"match": match, "moves": _int(payload.get("moves"), 0, MAX_SEQ, len(seq)),
                                 "time": float(_number(payload.get("time"), 0, 86400, 0)),
                                 "status": status, "seq": seq})
        elif event == "match_end" and host_msg:
            standings = _clean_players(payload.get("standings"))
            if self.match and payload.get("match_id") == self.match["id"] and standings is not None:
                reason = "ended_by_host" if payload.get("reason") == "ended_by_host" else "finished"
                self._end_match_locally(reason, [{k: s[k] for k in ("id", "name", "moves", "time", "status")}
                                                 for s in standings])

    def _on_player_update(self, p, payload):
        """Another player's moves, clock and status during the match."""
        seq = _moves(payload.get("seq"), MAX_SEQ)
        status = _status(payload.get("status"), ("solving", "solved", "failed"))
        if seq is None or status is None:
            return
        moves = _int(payload.get("moves"), 0, MAX_SEQ, 0)
        seconds = float(_number(payload.get("time"), 0, 86400, 0))
        if p["status"] in ("solved", "failed") and status != p["status"]:
            return  # a finished result stands
        if status == "solved" and p["status"] != "solved" and not self._solve_is_real(moves, seconds, seq):
            status = "failed"
            if p["status"] != "failed":
                self._events.append(("banner", f"{p['name']}'s solve did not check out and counts as failed"))
        p.update(moves=moves, time=seconds, status=status, seq=seq, time_at=time.time())
        self._check_match_end()

    def _solve_is_real(self, moves, seconds, seq):
        """A reported solve counts only if the shared scramble plus the player's own moves
        leave the cube solved, within the match's limits and at a human speed."""
        match = self.match
        if not seq or moves != len(seq) or moves > seconds * MAX_TPS + 2:
            return False
        if match["mode"] == "limited_moves" and match.get("move_limit") and moves > match["move_limit"]:
            return False
        if match["mode"] == "limited_time" and match.get("time_limit") and seconds > match["time_limit"] + 1:
            return False
        if self._match_started_at and seconds > time.time() - self._match_started_at + 2:
            return False  # longer than the match has been running here
        cube = RubiksCube(3)
        for move in match["scramble"] + seq:
            cube.execute_move(move)
        return cube.is_solved()

    def _on_join_request(self, pid, name):
        if pid in self.banned:
            self._send("join_rejected", target=pid, reason="kicked")
            return
        if pid in self.players:
            # A player coming back keeps their place, and in a match their cube and clock
            p = self.players[pid]
            p["connected"] = True
            p["name"] = name
            if self.in_match() and p["status"] == "left":
                p["status"] = "solving"
            self._publish()  # first: it tells the returning player who the host is
            if self.in_match():
                self._send("match_resume", target=pid, match=self.match, moves=p["moves"], time=p["time"],
                           status=p["status"], seq=p["seq"])
            return
        if len(self.players) >= MAX_PLAYERS:
            self._send("join_rejected", target=pid, reason="full")
            return
        if self.in_match():
            self.pending[pid] = name
            self._send("join_rejected", target=pid, reason="in_match")
            return
        self._add_player(pid, name)
        self._events.append(("banner", f"{name} joined the lobby"))
        self._publish()

    def _on_rejected(self, reason):
        if reason == "in_match":
            self.phase = "waiting"
            return
        self.leave(silent=True)
        if reason == "full":
            self._events.append(("popup", "Lobby is full", f"This lobby already has {MAX_PLAYERS} players."))
        else:
            self._events.append(("popup", "Cannot join", "You were removed from this lobby by the host."))
        self._events.append(("left",))

    def _apply_state(self, state):
        """Take the host's lobby state. Connection flags come from our own presence view."""
        players = _clean_players(state.get("players"))
        if players is None or self.user_id not in [p["id"] for p in players]:
            return  # broken, or not admitted (yet)
        first = self.phase in ("joining", "waiting")
        host_changed = not first and state.get("host_id") != self.host_id
        self.host_id = state.get("host_id")
        self.name = clean_lobby_name(state.get("name"))
        self.public = state.get("public") is True
        self.mode = _status(state.get("mode"), MODES) or self.mode
        self.time_limit = _int(state.get("time_limit"), 1, 3600, self.time_limit)
        self.move_limit = _int(state.get("move_limit"), 1, 1000, self.move_limit)
        old = self.players
        self.players = {}
        for entry in players:
            pid = entry["id"]
            prev = old.get(pid, {})
            p = self._player(pid, entry["name"])
            p.update(moves=entry["moves"], time=entry["time"], status=entry["status"],
                     ping=entry["ping"] if entry["ping"] is not None else prev.get("ping"),
                     seq=entry["seq"] or prev.get("seq", []))
            if pid != self.user_id and pid not in self.presence and self._presence_synced:
                p["connected"] = False
                p["dropped_at"] = prev.get("dropped_at") or time.time()
                p["drop_announced"] = prev.get("drop_announced", False)
            if pid == self.user_id and pid in old:
                # Our own live stats are more recent than the host's copy
                p.update(moves=prev["moves"], time=prev["time"], status=prev["status"], seq=prev["seq"])
            self.players[pid] = p
        if first:
            self.phase = "lobby"
            self._events.append(("banner", "Joined the lobby"))
        elif host_changed and self.host_id in self.players:
            self._events.append(("banner", f"{self.players[self.host_id]['name']} is now the host"))

    def _on_resume(self, data):
        """The host sent back the match we left, with our moves and clock."""
        match = data.get("match") or {}
        if self.in_match() and self.match and self.match.get("id") == match.get("id"):
            return  # never left it (a reconnect inside the same session)
        self.match = match
        self._match_started_at = None
        self.phase = "match"
        self.mode = match.get("mode", self.mode)
        self.time_limit = match.get("time_limit")
        self.move_limit = match.get("move_limit")
        me = self.players.get(self.user_id)
        if me:
            me.update(moves=data.get("moves", 0), time=data.get("time", 0), status=data.get("status", "solving"),
                      seq=data.get("seq") or [])
        self._last_sent_stats = None
        self._events.append(("resume_match", data))

    # ------------------------------------------------------------ matches
    def _begin_match(self, match):
        self.match = match
        self._match_started_at = time.time()
        self.phase = "match"
        self.mode = match["mode"]
        self.time_limit = match["time_limit"]
        self.move_limit = match["move_limit"]
        for p in self.players.values():
            p.update(moves=0, time=0, status="solving", seq=[], time_at=None)
        self._last_sent_stats = None
        self._events.append(("start_match", dict(match)))

    def _check_match_end(self):
        if not (self.is_host() and self.in_match()):
            return
        if any(p["status"] == "solving" for p in self.players.values()):
            return
        self._finish_match("finished")

    def _finish_match(self, reason):
        standings = self.standings()
        self._send("match_end", match_id=self.match["id"], reason=reason, standings=standings)
        self._end_match_locally(reason, standings)
        # Players who asked to join during the match get in now
        for pid, name in self.pending.items():
            if pid in self.presence and len(self.players) < MAX_PLAYERS:
                self._add_player(pid, name)
        self.pending.clear()
        self._publish()

    def _end_match_locally(self, reason, standings):
        self.last_standings = standings
        self.match = None
        self.phase = "lobby"
        self.players = {pid: p for pid, p in self.players.items() if p["status"] != "left"}
        for p in self.players.values():
            p["status"] = "waiting"
        self._events.append(("end_match", {"reason": reason, "standings": standings}))

    def standings(self):
        """Players ranked: solved by time then moves, then failed by moves, then the rest."""
        order = {"solved": 0, "solving": 1, "failed": 2, "left": 3, "waiting": 3}

        def key(p):
            if p["status"] == "solved":
                return (0, p["time"], p["moves"])
            return (order.get(p["status"], 3), p["moves"], p["time"])
        return [{"id": p["id"], "name": p["name"], "moves": p["moves"], "time": p["time"], "status": p["status"]}
                for p in sorted(self.players.values(), key=key)]

    # ------------------------------------------------------------ helpers
    def _player(self, pid, name):
        return {"id": pid, "name": name, "connected": True, "dropped_at": 0.0, "ping": None,
                "moves": 0, "time": 0.0, "status": "waiting", "seq": []}

    def _add_player(self, pid, name):
        self.players[pid] = self._player(pid, name)

    def _drop_player(self, pid):
        """A player left: during a match they stay in the standings as "left" until it ends."""
        p = self.players.get(pid)
        if p and self.in_match():
            # A finished result stands; a solve in progress waits as "left" for a comeback
            p["connected"] = False
            if p["status"] == "solving":
                p["status"] = "left"
        else:
            self._remove_player(pid)

    def _remove_player(self, pid):
        self.players.pop(pid, None)

    def _publish(self):
        """Host: send the canonical lobby state to everyone."""
        if not self.is_host():
            return
        players = [{"id": p["id"], "name": p["name"], "moves": p["moves"], "time": p["time"],
                    "status": p["status"], "ping": p["ping"], "seq": p["seq"]} for p in self.players.values()]
        self._send("lobby_state", host_id=self.host_id, mode=self.mode, time_limit=self.time_limit,
                   move_limit=self.move_limit, phase=self.phase, players=players, name=self.name,
                   public=self.public)

    def _send(self, event, **payload):
        if self.client:
            payload["from"] = self.user_id
            self.client.broadcast(event, payload)
