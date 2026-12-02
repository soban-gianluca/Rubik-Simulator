"""Discord Rich Presence: shows the game and the current mode on the player's Discord profile.

Everything that touches Discord runs in a daemon thread, so the game loop never waits on it.
If Discord is not running, or DISCORD_APP_ID is empty, the manager quietly does nothing."""
import threading
import time

DISCORD_APP_ID = "1577713382847553596"
LARGE_IMAGE = "logo"
SEND_INTERVAL = 15            # Discord ignores updates sent more often than this
RECONNECT_INTERVAL = 30       # how often to look for Discord again when it is not running


class DiscordPresence:
    def __init__(self):
        self._details = None
        self._state = None
        self._sent = None
        self._started = time.time()
        self._stop = threading.Event()
        if DISCORD_APP_ID:
            threading.Thread(target=self._loop, daemon=True).start()

    def set(self, details, state=None):
        """Latest status. Cheap enough to call every frame: it is only sent when it changes."""
        self._details, self._state = details, state

    def close(self):
        self._stop.set()

    def _loop(self):
        try:
            from pypresence import Presence
        except ImportError:
            return
        rpc = None
        while not self._stop.is_set():
            if rpc is None:
                try:
                    rpc = Presence(DISCORD_APP_ID)
                    rpc.connect()
                except Exception:
                    rpc = None
                    self._stop.wait(RECONNECT_INTERVAL)
                    continue
            status = (self._details, self._state)
            if status != self._sent and self._details:
                try:
                    rpc.update(details=self._details, state=self._state,
                               start=int(self._started), large_image=LARGE_IMAGE)
                    self._sent = status
                except Exception:
                    rpc = None  # Discord was closed: reconnect on the next turn
                    self._sent = None
                    continue
                self._stop.wait(SEND_INTERVAL)
            else:
                self._stop.wait(1)
        if rpc is not None:
            try:
                rpc.clear()
                rpc.close()
            except Exception:
                pass
