import threading
import time

import pygame

from src.managers.multiplayer_manager import MultiplayerManager
from src.ui import ui_style as ui
from src.ui.chat import ChatBox
from src.ui.popups import Dialog, ActionMenu

COUNTDOWN = 3.0  # seconds between a match starting and the first allowed move

QUALITY_ICON = {"good": "wifi", "fair": "wifi-high", "poor": "wifi-low", "offline": "wifi-off"}
QUALITY_COLOR = {"good": ui.SUCCESS, "fair": ui.ACCENT, "poor": ui.FACE["orange"], "offline": ui.DANGER}
STATUS_LABEL = {"solving": ("Solving", ui.MUTED), "solved": ("Solved", ui.SUCCESS),
                "failed": ("Failed", ui.DANGER), "waiting": ("Waiting", ui.DIM), "left": ("Left", ui.DIM)}


def ping_quality(ping):
    """Quality of another player's connection from the ping they report."""
    if ping is None:
        return "fair"
    return "good" if ping < 120 else "fair" if ping <= 250 else "poor"


class MultiplayerMixin:
    """Online lobbies: match flow, the in-game scoreboard, the network icon and popups."""

    def init_multiplayer(self):
        self.mp = MultiplayerManager(self.menu.user_manager)
        self.dialog = Dialog()
        self.dialog.sound_manager = self.sound_manager
        self.action_menu = ActionMenu()
        self.action_menu.sound_manager = self.sound_manager
        self.chat = ChatBox(self.mp.send_chat, self.mp.chat_wait)
        self.mp_countdown_end = None
        self._mp_was_in_lobby = False
        self.mp_status = None            # solving | solved | failed during a match
        self.mp_moves = []               # the local player's moves since the scramble
        self._mp_scramble_busy = False
        self._mp_pending_scramble = None
        self._mp_rows = []               # (screen rect, host can manage, player id) of scoreboard rows
        self._mp_hover_row = None
        self._mp_ping_slots = []         # (screen rect, ping text) of each row's connection icon
        self._mp_ping_tip = None         # the hovered one
        self._mp_net_rect = None
        self._mp_resumed = False         # this match was rejoined (achievements)
        self._mp_finish_ping = None      # ping when the local player solved (achievements)

    # ------------------------------------------------------------ state for other modules
    def mp_blocks_moves(self):
        if not self.mp.in_match():
            return False
        return self.mp_countdown_end is not None or self.mp_status != "solving"

    def popup_active(self):
        return self.dialog.active or self.action_menu.active

    def chat_visible(self):
        """The lobby chat shows in game, on the results and on the lobby page."""
        if not self.mp.in_lobby():
            return False
        return not self.menu.is_active() or self.menu.current_menu is self.menu.lobby_menu

    # ------------------------------------------------------------ per frame
    def update_multiplayer(self):
        # Entering a lobby ends a single player game in progress
        in_lobby = self.mp.in_lobby() or self.mp.phase == "waiting"
        if in_lobby and not self._mp_was_in_lobby and self.mp_status is None:
            self.request_new_game()
        if in_lobby != self._mp_was_in_lobby:
            self._mp_was_in_lobby = in_lobby
            self.apply_cube_size()  # lobbies play the 3x3; leaving brings the picked size back

        # The public lobby list is read only while its page is open
        browser = self.mp.browser
        if browser.active and not (self.menu.is_active() and self.menu.current_menu is self.menu.lobby_browser_menu):
            browser.close()
        browser.poll()

        for event in self.mp.poll():
            kind = event[0]
            if kind == "banner":
                self.show_banner(event[1])
            elif kind == "popup":
                self.dialog.notice(event[1], event[2])
            elif kind == "start_match":
                self.start_multiplayer_match(event[1])
            elif kind == "resume_match":
                self.resume_multiplayer_match(event[1])
            elif kind == "end_match":
                self._mp_match_ended(event[1])
            elif kind == "left":
                self._mp_left()
            elif kind == "became_host":
                self.enqueue_achievement_notifications(self.achievements_manager.record_became_host())

        # The host's scramble for a Limited Moves match is ready
        if self._mp_pending_scramble is not None:
            sequence, self._mp_pending_scramble = self._mp_pending_scramble, None
            self._mp_scramble_busy = False
            self.mp.start_match(sequence)

        if not self.mp.in_match():
            return
        now = time.time()
        if self.mp_countdown_end is not None and now >= self.mp_countdown_end:
            # Moves are allowed now; each player's clock starts with their own first move
            self.mp_countdown_end = None
            self.last_move_time = now
            self.sound_manager.play("menu_select")
        if self.mp_status == "solving" and self.mp_countdown_end is None:
            elapsed = now - self.start_time if self.start_time else 0.0
            self.mp.report_progress(self.move_counter, elapsed, "solving", self.mp_moves)

    # ------------------------------------------------------------ match flow
    def mp_request_start(self):
        """Host: make the shared scramble, then start the match for everyone."""
        if not self.mp.can_start() or self._mp_scramble_busy:
            return
        mode, time_limit, move_limit = self.mp.mode, self.mp.time_limit, self.mp.move_limit
        if mode == "limited_moves":
            # The solver check can take a second: keep the window responsive
            self._mp_scramble_busy = True

            def work():
                self._mp_pending_scramble = self._scramble_sequence_for(mode, time_limit, move_limit)
            threading.Thread(target=work, daemon=True).start()
        else:
            self.mp.start_match(self._scramble_sequence_for(mode, time_limit, move_limit))

    def start_multiplayer_match(self, match, resume=None):
        """Set up a match's cube. ``resume`` (moves, time, status, seq) puts a returning
        player back where they left: the scramble and their own moves are replayed."""
        mode = match["mode"]
        menu = self.menu
        menu.selected_difficulty = mode
        menu.difficulty_ever_selected = True
        if match.get("time_limit"):
            menu.selected_time_limit = match["time_limit"]
        if match.get("move_limit"):
            menu.selected_move_limit = match["move_limit"]
        self.difficulty_change_count = max(1, self.difficulty_change_count)

        self.results_window.close_results()
        self.action_menu.close()
        self.stop_menu_idle_shuffle()
        self.renderer.set_background_mode(mode)
        self.request_new_game()
        seq = list(resume.get("seq") or []) if resume else []
        self.scramble_cube_by_difficulty(mode, sequence=list(match["scramble"]) + seq)
        self.update_animated_scramble()  # the instant scramble ends now, not next frame
        self.new_game_requested = False
        self.game_started = True
        if not hasattr(self, '_ever_started'):
            self.renderer.rotation_y = -45
            self.renderer.rotation_x = 35
        self._ever_started = True
        self.auto_rotate = False

        self.mp_moves = seq
        self._mp_resumed = bool(resume)
        self._mp_finish_ping = None
        if not resume and self.mp.is_host():
            self.enqueue_achievement_notifications(self.achievements_manager.record_hosted_match())
        if resume:
            status = resume.get("status", "solving")
            self.mp_status = status
            self.mp_countdown_end = None
            self.move_counter = int(resume.get("moves", len(seq)))
            self.start_time = time.time() - float(resume.get("time", 0)) if self.move_counter else None
            if status == "solved":
                self.cube_solved = True
            elif status == "failed":
                self.game_over = True
            self.show_banner("Back in the match where you left it")
        else:
            self.mp_status = "solving"
            self.mp_countdown_end = time.time() + COUNTDOWN
        menu.refresh_main_menu_buttons()
        if menu.is_active() and not (menu.is_animating and not menu.is_opening):
            menu.toggle()

    def resume_multiplayer_match(self, data):
        self.start_multiplayer_match(data["match"], resume=data)

    def mp_record_move(self, move):
        """Called for every counted move of the local player during a match."""
        if self.mp.in_match() and self.mp_status == "solving":
            self.mp_moves.append(move)

    def mp_finish(self, status):
        """The local player solved the cube or ran out of time or moves."""
        if self.mp_status != "solving":
            return
        self.mp_status = status
        elapsed = time.time() - self.start_time if self.start_time else 0.0
        self.mp.report_progress(self.move_counter, elapsed, status, self.mp_moves)
        if status == "solved":
            self._mp_finish_ping = self.mp.latency_ms()
            self.sound_manager.play_with_music_duck("winning")
            self.show_banner(f"Solved in {ui.format_clock(elapsed, decimals=True)}. Waiting for the others")
        else:
            self.sound_manager.play_with_music_duck("fail")

    def _mp_match_ended(self, data):
        self.mp_countdown_end = None
        self.mp_status = None
        self.game_over = True  # the cube stays as it is until the next match
        self.action_menu.close()
        if data["reason"] == "ended_by_host" and not self.mp.is_host():
            self.show_banner("The host ended the match")
        if self.menu.is_active() and not (self.menu.is_animating and not self.menu.is_opening):
            self.menu.toggle()
        self.results_window.show_match_results(data["standings"], self.mp.user_id, self.menu.selected_difficulty,
                                               ended_by_host=data["reason"] == "ended_by_host")
        if data["reason"] != "ended_by_host" and any(s["id"] == self.mp.user_id for s in data["standings"]):
            self.enqueue_achievement_notifications(self.achievements_manager.record_match(
                data["standings"], self.mp.user_id, self.menu.selected_difficulty,
                resumed=self._mp_resumed, ping_ms=self._mp_finish_ping))

    def _mp_left(self):
        """This client is no longer in a lobby: back to the multiplayer page."""
        was_racing = self.mp_status is not None
        self.mp_countdown_end = None
        self.mp_status = None
        self.action_menu.close()
        self.results_window.close_results()
        if was_racing:
            self.request_new_game()  # resuming starts a fresh solo game
        if not self.menu.is_active() or (self.menu.is_animating and not self.menu.is_opening):
            self.menu.toggle()
        self.menu.open_multiplayer(silent=True)

    # ------------------------------------------------------------ confirmations
    def mp_confirm_leave(self):
        if self.mp.is_host() and self.mp.connected_count() > 1:
            successor = self.mp._successor(exclude=self.mp.user_id)
            name = self.mp.players[successor]["name"] if successor else "the next player"
            body = (f"The other players stay in the lobby and {name}, who joined first, becomes the host.")
        else:
            body = "You can join again later with the same code while the lobby is open."
        self.dialog.confirm("Leave the lobby?", body, "Leave", self.mp.leave)

    def mp_confirm_kick(self, player_id):
        name = self.mp.players.get(player_id, {}).get("name", "this player")
        self.dialog.confirm(f"Remove {name}?", f"{name} leaves the lobby and cannot join it again.",
                            "Remove", lambda: self.mp.kick(player_id))

    def mp_confirm_give_host(self, player_id):
        name = self.mp.players.get(player_id, {}).get("name", "this player")
        self.dialog.confirm(f"Make {name} the host?",
                            f"{name} will pick the modes, start matches and manage players. You stay as a guest.",
                            "Make host", lambda: self.mp.give_host(player_id), variant="primary")

    def mp_confirm_end_match(self):
        self.dialog.confirm("End the match for everyone?",
                            "Every player goes back to the lobby and this match is not finished.",
                            "End match", self.mp.end_match)

    def mp_open_player_actions(self, anchor_rect, player_id):
        name = self.mp.players.get(player_id, {}).get("name", "Player")
        self.action_menu.open(anchor_rect, name, [
            ("Make host", "crown", ui.TEXT, lambda: self.mp_confirm_give_host(player_id)),
            ("Remove from lobby", "user-x", ui.DANGER, lambda: self.mp_confirm_kick(player_id)),
        ])

    # ------------------------------------------------------------ input
    def handle_popup_event(self, event):
        """Popups take input before everything else. Returns True if consumed."""
        if self.dialog.active:
            return self.dialog.handle_event(event)
        if self.action_menu.active:
            return self.action_menu.handle_event(event)
        return False

    def handle_chat_event(self, event):
        """Enter opens the chat (the results window keeps Enter for its buttons); while open
        it takes the keyboard. Returns True if consumed."""
        if not self.chat_visible():
            self.chat.hide()
            return False
        if (not self.chat.active and event.type == pygame.KEYDOWN
                and event.key in (pygame.K_RETURN, pygame.K_KP_ENTER) and not self.results_window.active):
            self.chat.open()
            return True
        return self.chat.handle_event(event)

    def mp_scoreboard_click(self, pos):
        """A click on the three dots of a scoreboard row (host only)."""
        if not self.mp.is_host():
            return False
        for rect, manageable, pid in self._mp_rows:
            if manageable and rect.collidepoint(pos):
                dots = pygame.Rect(rect.right - ui.px(44), rect.y, ui.px(36), rect.height)
                self.mp_open_player_actions(dots, pid)
                return True
        return False

    def mp_hover(self, pos):
        """Update the hovered scoreboard row. Returns True if the pointer is on a clickable row."""
        self._mp_hover_row = None
        self._mp_ping_tip = next(((slot, text) for slot, text in self._mp_ping_slots if slot.collidepoint(pos)), None)
        for rect, manageable, pid in self._mp_rows:
            if rect.collidepoint(pos):
                self._mp_hover_row = pid
                return manageable
        return False

    # ------------------------------------------------------------ drawing
    def network_icon(self, size):
        q = self.mp.connection_quality()
        return ui.icon(QUALITY_ICON[q], size, QUALITY_COLOR[q])

    def _render_chat(self):
        """Bottom left; on the lobby page it stays in the free space left of the page."""
        if not self.chat_visible():
            self.chat.hide()
            return
        m = self._hud_margin()
        width = ui.px(440)
        if self.menu.is_active():
            page_w = self.menu.pages[self.menu.lobby_menu]["width"]
            width = max(ui.px(240), min(width, (self.width - page_w) // 2 - 2 * m))
        surf = self.chat.render(self.mp.chat, self.mp.user_id, width)
        x, y = m, self.height - m - surf.get_height()
        self.chat.place(x, y, surf.get_size())
        self._blit_gl(surf, x, y)

    def _render_mp_countdown(self):
        if self.mp_countdown_end is None:
            return
        left = self.mp_countdown_end - time.time()
        number = str(max(1, int(left) + 1))
        fnt = ui.display_font(ui.SIZE_DISPLAY * 2)
        frac = left - int(left)
        text = ui.render(number, fnt, ui.TEXT)
        surf = pygame.Surface((text.get_width() + ui.px(80), text.get_height() + ui.px(40)), pygame.SRCALPHA)
        surf.blit(text, (ui.px(40), ui.px(20)))
        surf.set_alpha(int(255 * min(1.0, frac * 3)))
        self._blit_gl(surf, (self.width - surf.get_width()) // 2, (self.height - surf.get_height()) // 2)

    def _render_mp_scoreboard(self, alpha=1.0):
        """Live standings on the left: rank, name, moves, time and status of every player."""
        mp = self.mp
        players = mp.player_list()
        if not players:
            return
        now = time.time()
        in_match = mp.in_match()
        if in_match:
            order = {p["id"]: i for i, p in enumerate(mp.standings())}
            players.sort(key=lambda p: order.get(p["id"], 99))

        f_head = ui.display_font(ui.SIZE_H3)
        f_small = ui.body_font(ui.SIZE_CAPTION)
        f_name = ui.body_font(ui.SIZE_SMALL, bold=True)
        f_num = ui.mono_font(ui.SIZE_SMALL, bold=True)
        pad = ui.px(16)
        row_h = ui.px(46)
        width = ui.px(600)
        title_h = f_head.get_height() + ui.px(4)
        head_h = title_h + f_small.get_linesize() + ui.px(6)
        height = pad + head_h + row_h * len(players) + pad
        m = self._hud_margin()
        x0 = m
        y0 = m + (ui.px(56) if self.show_fps else 0)

        surf = pygame.Surface((width, height), pygame.SRCALPHA)
        ui.fill_rect(surf, (*ui.SURFACE, 232), surf.get_rect(), ui.radius(14))
        ui.fill_rect(surf, ui.LINE, surf.get_rect(), ui.radius(14), width=max(1, ui.px(1.5)))

        # Header: lobby code and network quality, then the column titles
        title_cy = pad + title_h // 2
        ui.draw_text(surf, f"Lobby {mp.code}", f_head, ui.TEXT, (pad, title_cy + ui.px(2)), "midleft")
        icon_s = ui.px(24)
        net = self.network_icon(icon_s)
        ping = mp.latency_ms()
        offline = mp.connection_quality() == "offline"
        ping_text = "Offline" if offline else f"{int(ping)} ms" if ping is not None else ""
        r = ui.draw_text(surf, ping_text, f_small, ui.MUTED, (width - pad, title_cy), "midright")
        if net:
            surf.blit(net, (r.left - ui.px(8) - icon_s, title_cy - icon_s // 2))
        cols_y = pad + head_h - ui.px(2)
        ui.draw_text(surf, "Moves", f_small, ui.DIM, (width - pad - ui.px(150), cols_y), "bottomright")
        ui.draw_text(surf, "Time", f_small, ui.DIM, (width - pad - ui.px(40), cols_y), "bottomright")

        self._mp_rows = []
        self._mp_ping_slots = []
        y = pad + head_h
        for rank, p in enumerate(players, 1):
            row = pygame.Rect(ui.px(8), y, width - ui.px(16), row_h)
            me = p["id"] == mp.user_id
            hovered = self._mp_hover_row == p["id"]
            if me or hovered:
                ui.fill_rect(surf, ui.SURFACE_2, row, ui.radius(8))
            if me:
                bar = pygame.Rect(row.x, row.y + ui.px(10), max(3, ui.px(4)), row_h - ui.px(20))
                ui.fill_rect(surf, ui.ACCENT, bar, bar.width // 2)
            cy = row.centery
            ui.draw_text(surf, str(rank), f_num, ui.ACCENT if rank == 1 and in_match else ui.MUTED,
                         (pad + ui.px(4), cy), "midleft")
            nx = pad + ui.px(34)
            if p["id"] == mp.host_id:
                crown = ui.icon("crown", ui.px(18), ui.ACCENT)
                if crown:
                    surf.blit(crown, (nx, cy - ui.px(9)))
                nx += ui.px(26)
            name_color = ui.TEXT if p["connected"] else ui.DIM
            ui.draw_text(surf, ui.ellipsize(p["name"], f_name, width - nx - ui.px(222)), f_name, name_color,
                         (nx, cy - ui.px(9)), "midleft")
            if not p["connected"] and p["status"] != "left":
                label, color = "Reconnecting", ui.FACE["orange"]
            else:
                label, color = STATUS_LABEL.get(p["status"], ("", ui.MUTED))
            ui.draw_text(surf, label, f_small, color, (nx, cy + ui.px(11)), "midleft")

            # Moves and time; a solving player's clock runs on from their last update
            t = p["time"]
            if me and self.mp_status == "solving":
                t = now - self.start_time if self.start_time else 0.0
            elif p["status"] == "solving" and in_match and p.get("time_at") and p["moves"] > 0:
                t += now - p["time_at"]
            ui.draw_text(surf, str(p["moves"]), f_num, ui.TEXT, (width - pad - ui.px(150), cy), "midright")
            ui.draw_text(surf, ui.format_clock(t, decimals=True), f_num, ui.TEXT, (width - pad - ui.px(40), cy), "midright")

            # Connection of the player, or the three dots for the host
            manageable = mp.is_host() and not me
            if manageable and hovered:
                dots = pygame.Rect(width - pad - ui.px(36), cy - ui.px(18), ui.px(36), ui.px(36))
                ui.fill_rect(surf, ui.SURFACE_3, dots, ui.radius(8))
                ic = ui.icon("ellipsis-vertical", ui.px(22), ui.TEXT)
                if ic:
                    surf.blit(ic, ic.get_rect(center=dots.center))
            else:
                q = "offline" if not p["connected"] else (mp.connection_quality() if me else ping_quality(p["ping"]))
                ic = ui.icon(QUALITY_ICON[q], ui.px(20), QUALITY_COLOR[q])
                if ic:
                    surf.blit(ic, (width - pad - ui.px(28), cy - ui.px(10)))
            self._mp_rows.append((row.move(x0, y0), manageable, p["id"]))
            # Hovering the connection icon (or the host's three dots in its place) shows the ping
            ping = mp.latency_ms() if me else p["ping"]
            offline = not p["connected"] or (me and mp.connection_quality() == "offline")
            ping_text = "Offline" if offline else f"{int(ping)} ms" if ping is not None else None
            if ping_text:
                slot = pygame.Rect(width - pad - ui.px(36), cy - ui.px(18), ui.px(36), ui.px(36))
                self._mp_ping_slots.append((slot.move(x0, y0), ping_text))
            y += row_h

        if alpha < 1.0:
            surf.set_alpha(int(255 * alpha))
        self._blit_gl(surf, x0, y0)

        if self._mp_ping_tip and alpha >= 0.99 and not self.popup_active():
            self._render_ping_tip(*self._mp_ping_tip)

    def _render_ping_tip(self, slot, text):
        """Small label to the right of the hovered connection icon."""
        f = ui.mono_font(ui.SIZE_SMALL, bold=True)
        pad_x, pad_y = ui.px(12), ui.px(6)
        w, h = ui.text_width(text, f) + pad_x * 2, f.get_height() + pad_y * 2
        tip = pygame.Surface((w, h), pygame.SRCALPHA)
        ui.fill_rect(tip, ui.SURFACE_2, tip.get_rect(), ui.radius(8))
        ui.fill_rect(tip, ui.LINE, tip.get_rect(), ui.radius(8), width=max(1, ui.px(1.5)))
        ui.draw_text(tip, text, f, ui.TEXT, (w // 2, h // 2), "center")
        self._blit_gl(tip, slot.right + ui.px(12), slot.centery - h // 2)
