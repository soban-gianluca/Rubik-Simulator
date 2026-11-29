"""Minimal Supabase Realtime client (Phoenix channel protocol) for one channel.

The socket runs in a daemon thread. Everything received is put on ``events`` as
(kind, data) tuples for the main thread to drain; nothing here touches the game.
Kinds: "status" (str), "joined", "join_error" (str), "broadcast" ((event, payload)),
"presence_state" (dict), "presence_diff" (dict).
"""
import json
import queue
import threading
import time

import websocket

from src.managers.supabase_manager import SUPABASE_URL, SUPABASE_KEY

HEARTBEAT_INTERVAL = 5.0     # seconds; each reply is also a latency sample
RECONNECT_BUDGET = 30.0      # seconds of failed reconnecting before giving up
BACKOFF = (1, 2, 4, 8)


class RealtimeClient:
    def __init__(self, topic, presence_key):
        self.topic = f"realtime:{topic}"
        self.presence_key = presence_key
        self.events = queue.Queue()
        self.status = "connecting"   # connecting | connected | reconnecting | offline
        self.latency_ms = None
        self.loss = False            # the last heartbeat went unanswered
        self._ws = None
        self._lock = threading.Lock()
        self._stopped = threading.Event()
        self._ref = 0
        self._join_ref = None
        self._joined = False
        self._track_meta = None
        self._hb_ref = None
        self._hb_sent = 0.0
        self._samples = []
        self._missed = 0

    # ------------------------------------------------------------ public
    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
        threading.Thread(target=self._heartbeat_loop, daemon=True).start()

    def stop(self):
        """Leave the channel and close the socket."""
        if self._stopped.is_set():
            return
        self._send(self.topic, "phx_leave", {})
        self._stopped.set()
        ws = self._ws
        if ws:
            try:
                ws.close()
            except Exception:
                pass

    def broadcast(self, event, payload):
        if self._joined:
            self._send(self.topic, "broadcast", {"type": "broadcast", "event": event, "payload": payload})

    def track(self, meta):
        """Publish this client's presence; repeated after every reconnect."""
        self._track_meta = meta
        if self._joined:
            self._send(self.topic, "presence", {"type": "presence", "event": "track", "payload": meta})

    # ------------------------------------------------------------ socket
    def _url(self):
        return (SUPABASE_URL.replace("https://", "wss://")
                + f"/realtime/v1/websocket?apikey={SUPABASE_KEY}&vsn=1.0.0")

    def _set_status(self, status):
        if status != self.status:
            self.status = status
            self.events.put(("status", status))

    def _run(self):
        lost_since = None
        attempt = 0
        while not self._stopped.is_set():
            ws = websocket.WebSocketApp(self._url(), on_open=self._on_open, on_message=self._on_message)
            self._ws = ws
            ws.run_forever(ping_interval=0)
            self._joined = False
            if self._stopped.is_set():
                break
            # Connection lost or never made: retry with backoff inside the budget
            now = time.time()
            if self.status == "connected" or lost_since is None:
                lost_since, attempt = now, 0
            if now - lost_since >= RECONNECT_BUDGET:
                self._set_status("offline")
                self._stopped.set()
                break
            if self.status != "connecting":  # a first connection that fails stays "connecting"
                self._set_status("reconnecting")
            self._stopped.wait(BACKOFF[min(attempt, len(BACKOFF) - 1)])
            attempt += 1

    def _on_open(self, ws):
        self._missed = 0
        self._hb_ref = None
        self._hb_sent = 0.0  # the first heartbeat goes out at once: a latency sample right away
        self._join_ref = self._next_ref()
        payload = {"config": {"broadcast": {"self": False, "ack": False},
                              "presence": {"key": self.presence_key, "enabled": True}, "private": False},
                   "access_token": SUPABASE_KEY}
        self._send(self.topic, "phx_join", payload, ref=self._join_ref)

    def _on_message(self, ws, raw):
        try:
            msg = json.loads(raw)
        except ValueError:
            return
        if not isinstance(msg, dict) or not isinstance(msg.get("payload") or {}, dict):
            return  # broadcasts carry what other clients sent: ignore anything malformed
        event, payload, ref = msg.get("event"), msg.get("payload") or {}, msg.get("ref")
        if event == "phx_reply":
            if ref is not None and ref == self._hb_ref:
                self._hb_ref = None
                self._missed = 0
                self.loss = False
                self._samples = (self._samples + [(time.time() - self._hb_sent) * 1000])[-4:]
                self.latency_ms = sum(self._samples) / len(self._samples)
            elif ref is not None and ref == self._join_ref:
                if payload.get("status") == "ok":
                    self._joined = True
                    self._set_status("connected")
                    self.events.put(("joined", None))
                    if self._track_meta is not None:
                        self.track(self._track_meta)
                else:
                    self.events.put(("join_error", str(payload.get("response"))))
        elif msg.get("topic") != self.topic:
            return
        elif event == "broadcast":
            self.events.put(("broadcast", (payload.get("event"), payload.get("payload") or {})))
        elif event in ("presence_state", "presence_diff"):
            self.events.put((event, payload))
        elif event in ("phx_error", "phx_close") and not self._stopped.is_set():
            # The server dropped the channel: reconnecting rejoins it
            try:
                ws.close()
            except Exception:
                pass

    def _heartbeat_loop(self):
        while not self._stopped.wait(0.25):
            ws = self._ws
            if ws is None or not getattr(ws, "sock", None) or not ws.sock.connected:
                continue
            if time.time() - self._hb_sent < HEARTBEAT_INTERVAL:
                continue
            if self._hb_ref is not None:
                # The previous heartbeat got no reply
                self._missed += 1
                self.loss = True
                if self._missed >= 2:
                    # Two silent intervals: the link is dead even if the socket looks open
                    try:
                        ws.close()
                    except Exception:
                        pass
                    continue
            self._hb_ref = self._next_ref()
            self._hb_sent = time.time()
            self._send("phoenix", "heartbeat", {}, ref=self._hb_ref, join_ref=False)

    def _next_ref(self):
        with self._lock:
            self._ref += 1
            return str(self._ref)

    def _send(self, topic, event, payload, ref=None, join_ref=True):
        ws = self._ws
        if ws is None:
            return
        msg = {"topic": topic, "event": event, "payload": payload, "ref": ref or self._next_ref()}
        if join_ref:
            msg["join_ref"] = self._join_ref
        try:
            with self._lock:
                ws.send(json.dumps(msg))
        except Exception:
            pass  # the socket is closing; the reconnect loop takes over
