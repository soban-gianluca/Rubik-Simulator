import pygame
import pyperclip
from pygame_menu.locals import ALIGN_LEFT

from src.managers.multiplayer_manager import MAX_PLAYERS, MODES, CODE_ALPHABET, CODE_LENGTH
from src.ui import ui_style as ui
from src.ui.menu.common import _batched, _first_arg

QUALITY_ICON = {"good": "wifi", "fair": "wifi-high", "poor": "wifi-low", "offline": "wifi-off"}
QUALITY_COLOR = {"good": ui.SUCCESS, "fair": ui.ACCENT, "poor": ui.FACE["orange"], "offline": ui.DANGER}


def _ping_quality(ping):
    if ping is None:
        return "fair"
    return "good" if ping < 120 else "fair" if ping <= 250 else "poor"


class MultiplayerMixin:
    """The Multiplayer page (host or join with a code) and the lobby page."""

    mp_join_code = ""
    mp_join_error = None
    _mp_page_sig = None

    @property
    def mp(self):
        return self.game.mp

    # ================================================================ navigation
    def open_multiplayer(self, silent=False):
        """Open the lobby page when in a lobby, else the host / join page."""
        if not silent:
            self.sound_manager.play("menu_select")
        if not self.user_manager.is_setup_completed():
            self.show_user_setup(on_done=lambda: self.open_multiplayer(silent=True))
            return
        if self.mp.in_lobby() or self.mp.phase == "waiting":
            self._build_lobby_page(self.lobby_menu)
            self._change_menu(self.lobby_menu)
        else:
            self._build_multiplayer_page(self.multiplayer_menu)
            self._change_menu(self.multiplayer_menu)
            if self.mp.phase is None:
                self._focus_input(self.multiplayer_menu, "mp_code_input")
        self._mp_page_sig = self._mp_signature()

    def _mp_host(self):
        self.sound_manager.play("menu_select")
        self.mp_join_error = None
        self.mp.host()
        self._build_multiplayer_page(self.multiplayer_menu)

    def _mp_join(self, *_):
        code = "".join(ch for ch in self.mp_join_code.upper() if not ch.isspace())
        if len(code) != CODE_LENGTH or any(ch not in CODE_ALPHABET for ch in code):
            self.mp_join_error = f"Enter the {CODE_LENGTH} character code the host shared."
            self._build_multiplayer_page(self.multiplayer_menu)
            self._focus_input(self.multiplayer_menu, "mp_code_input")
            return
        self.sound_manager.play("menu_select")
        self.mp_join_error = None
        self.mp.join(code)
        self._build_multiplayer_page(self.multiplayer_menu)

    def _mp_cancel_join(self):
        self.sound_manager.play("menu_select")
        self.mp.leave(silent=True)
        self._build_multiplayer_page(self.multiplayer_menu)

    def _on_mp_code_change(self, value):
        self.mp_join_code = value

    def _mp_copy_code(self):
        self.sound_manager.play("menu_select")
        try:
            pyperclip.copy(self.mp.code)  # the clipboard library pygame-menu's text inputs use
            self.game.show_banner("Lobby code copied")
        except Exception:
            self.game.show_banner(f"Could not copy. The code is {self.mp.code}")

    def _mp_set_mode(self, mode):
        self.sound_manager.play("menu_select")
        self.mp.set_mode(mode)

    def _mp_set_limit(self, kind, value):
        self.sound_manager.play("menu_select")
        if kind == "time":
            self.mp.set_mode(self.mp.mode, time_limit=value)
        else:
            self.mp.set_mode(self.mp.mode, move_limit=value)

    def _mp_player_clicked(self, holder, pid):
        widget = holder.get("widget")
        if widget is None or not self.mp.is_host() or pid == self.mp.user_id:
            return
        self.sound_manager.play("menu_select")
        rect = widget.get_rect(to_real_position=True)
        dots = pygame.Rect(rect.right - ui.px(64), rect.y + ui.px(10), ui.px(44), rect.height - ui.px(20))
        self.game.mp_open_player_actions(dots, pid)

    def _mp_resume(self):
        self._play_current_difficulty()

    # ================================================================ live refresh
    def _mp_signature(self):
        """Everything the multiplayer pages show; they are rebuilt when it changes."""
        mp = self.game.mp if self.game else None
        if mp is None:
            return None
        players = tuple((p["id"], p["name"], p["connected"], p["status"], _ping_quality(p["ping"]))
                        for p in mp.players.values())
        return (mp.phase, mp.code, mp.host_id, mp.mode, mp.time_limit, mp.move_limit, players,
                mp.connection_quality(), self.game._mp_scramble_busy)

    def _mp_update_pages(self):
        current = self.current_menu
        if current not in (getattr(self, "multiplayer_menu", None), getattr(self, "lobby_menu", None)):
            return
        sig = self._mp_signature()
        if sig == self._mp_page_sig:
            return
        self._mp_page_sig = sig
        in_lobby = self.mp.in_lobby() or self.mp.phase == "waiting"
        if current is self.multiplayer_menu and in_lobby:
            self.open_multiplayer(silent=True)  # joined or hosted: show the lobby
            return
        if current is self.lobby_menu and not in_lobby:
            self.open_multiplayer(silent=True)
            return
        if current is self.lobby_menu:
            self._build_lobby_page(self.lobby_menu)
        else:
            self._build_multiplayer_page(self.multiplayer_menu)
        self._update_hover(pygame.mouse.get_pos())

    # ================================================================ pages
    @_batched(_first_arg)
    def _build_multiplayer_page(self, menu):
        menu.clear()
        width = self.pages[menu]["width"]
        mp = self.mp
        busy = mp.phase == "joining"
        self._spacer(menu, 24)
        self._text(menu, f"Race friends on the same scramble. Up to {MAX_PLAYERS} players per lobby.",
                   ui.body_font(), ui.MUTED)

        self._section(menu, "Host")
        self._text(menu, "Create a lobby, then share its code with the other players.", ui.body_font(ui.SIZE_SMALL),
                   ui.MUTED)
        self._spacer(menu, 16)
        hosting = busy and mp.host_id == mp.user_id
        self._button(menu, "Creating the lobby" if hosting else "Host a lobby", self._mp_host if not busy else None,
                     w=width, h=ui.px(64), variant="primary", icon_name="users", button_id="mp_host").readonly = busy

        self._section(menu, "Join")
        label_f = ui.body_font(ui.SIZE_SMALL, bold=True)
        self._text(menu, "Lobby code", label_f, ui.TEXT)
        self._spacer(menu, 8)
        field_h = ui.px(60)
        field = menu.add.frame_v(width, field_h, padding=0, background_color=ui.SURFACE_2,
                                 border_width=max(1, ui.px(1.5)), border_color=ui.LINE)
        field._pack_margin_warning = False
        text_input = menu.add.text_input(
            "", default=self.mp_join_code, maxchar=CODE_LENGTH, textinput_id="mp_code_input",
            onchange=self._on_mp_code_change, onreturn=self._mp_join,
            font_name=ui.FONT_MONO, font_size=ui.fs(ui.SIZE_BODY), font_color=ui.TEXT,
            input_underline="", copy_paste_enable=True, password=False)
        text_input._ui_ring_frame = field
        if busy:
            text_input.readonly = True
        field.pack(menu.add.vertical_margin(max(0, (field_h - text_input.get_height()) // 2)))
        field.pack(text_input, align=ALIGN_LEFT, margin=(ui.px(16), 0))
        self._spacer(menu, 8)
        small = ui.body_font(ui.SIZE_SMALL)
        if busy and not hosting:
            self._text(menu, f"Looking for lobby {mp.code}", small, ui.ACCENT)
        elif self.mp_join_error:
            self._text(menu, self.mp_join_error, small, ui.DANGER)
        else:
            self._text(menu, f"{CODE_LENGTH} letters and numbers. Paste with Ctrl+V.", small, ui.MUTED)
        self._spacer(menu, 24)
        if busy:
            self._button(menu, "Cancel", self._mp_cancel_join, w=width, h=ui.px(60), button_id="mp_cancel")
        else:
            self._button(menu, "Join lobby", self._mp_join, w=width, h=ui.px(60), button_id="mp_join")
        self._spacer(menu, 48)

    @_batched(_first_arg)
    def _build_lobby_page(self, menu):
        menu.clear()
        width = self.pages[menu]["width"]
        mp = self.mp
        gap = self.L.gap
        self._spacer(menu, 24)

        # Code panel with the copy button, and this client's connection
        panel_h = ui.px(112)
        frame = menu.add.frame_h(width, panel_h, padding=0)
        frame._pack_margin_warning = False
        copy_w = ui.px(170)
        info_w = width - copy_w - gap
        frame.pack(self._surface(menu, self._lobby_code_surface(info_w, panel_h)))
        frame.pack(menu.add.horizontal_margin(gap))
        frame.pack(self._custom_button(menu, "Copy code", self._mp_copy_code, copy_w, panel_h, self._paint_button,
                                       button_id="mp_copy", variant="secondary", icon="copy",
                                       ref_font=ui.SIZE_SMALL))

        if mp.phase == "waiting":
            self._section(menu, "Waiting")
            self._text(menu, "A match is being played in this lobby. You join it as soon as the match ends.",
                       ui.body_font(), ui.MUTED)
            self._spacer(menu, 32)
            self._button(menu, "Leave lobby", self.game.mp_confirm_leave, w=width, h=ui.px(60), variant="danger",
                         icon_name="log-out")
            self._spacer(menu, 48)
            return

        # Players
        players = mp.player_list()
        self._section(menu, f"Players  {len(players)} / {MAX_PLAYERS}")
        for p in players:
            holder = {}
            manageable = mp.is_host() and p["id"] != mp.user_id
            widget = self._custom_button(menu, p["name"], lambda h=holder, pid=p["id"]: self._mp_player_clicked(h, pid),
                                         width, ui.px(64), self._paint_player_row, pid=p["id"], manageable=manageable)
            widget.readonly = not manageable
            holder["widget"] = widget
            self._spacer(menu, 6)

        # Mode
        host = mp.is_host()
        self._section(menu, "Mode" if host else "Mode chosen by the host")
        chip_w = (width - gap * (len(MODES) - 1)) // len(MODES)
        row = menu.add.frame_h(width, ui.px(88), padding=0)
        row._pack_margin_warning = False
        for i, mode in enumerate(MODES):
            if i:
                row.pack(menu.add.horizontal_margin(gap))
            chip = self._custom_button(menu, self.game_modes[mode]["name"], lambda m=mode: self._mp_set_mode(m),
                                       chip_w, ui.px(88), self._paint_mode_chip, mode=mode, selected=mp.mode == mode)
            chip.readonly = not host or mp.in_match()
            row.pack(chip)
        if mp.mode in ("limited_time", "limited_moves"):
            self._spacer(menu, 14)
            if mp.mode == "limited_time":
                options, current, kind = self.time_limit_options, mp.time_limit, "time"
                label = self._format_time_display
            else:
                options, current, kind = self.move_limit_options, mp.move_limit, "moves"
                label = lambda v: f"{v} moves"
            tab_gap = ui.px(8)
            tab_w = (width - tab_gap * (len(options) - 1)) // len(options)
            tabs = menu.add.frame_h(width, ui.px(48), padding=0)
            tabs._pack_margin_warning = False
            for i, value in enumerate(options):
                if i:
                    tabs.pack(menu.add.horizontal_margin(tab_gap))
                tab = self._custom_button(menu, label(value), lambda v=value: self._mp_set_limit(kind, v),
                                          tab_w, ui.px(48), self._paint_tab, selected=value == current)
                tab.readonly = not host or mp.in_match()
                tabs.pack(tab)

        # Actions
        self._spacer(menu, 36)
        bw = (width - gap) // 2
        actions = menu.add.frame_h(width, ui.px(64), padding=0)
        actions._pack_margin_warning = False
        if mp.in_match():
            actions.pack(self._button(menu, "Resume match", self._mp_resume, w=bw, h=ui.px(64), variant="primary"))
            actions.pack(menu.add.horizontal_margin(gap))
            if host:
                actions.pack(self._button(menu, "End match for everyone", self.game.mp_confirm_end_match, w=bw,
                                          h=ui.px(64), variant="danger"))
            else:
                actions.pack(self._button(menu, "Leave lobby", self.game.mp_confirm_leave, w=bw, h=ui.px(64),
                                          variant="danger", icon_name="log-out"))
        else:
            if host:
                busy = self.game._mp_scramble_busy
                ready = mp.can_start() and not busy
                start_label = "Starting" if busy else "Start match" if ready else "Waiting for players"
                start = self._button(menu, start_label, self.game.mp_request_start, w=bw, h=ui.px(64),
                                     variant="primary", button_id="mp_start")
                start.readonly = not ready
                actions.pack(start)
            else:
                actions.pack(self._surface(menu, self._waiting_surface(bw, ui.px(64))))
            actions.pack(menu.add.horizontal_margin(gap))
            actions.pack(self._button(menu, "Leave lobby", self.game.mp_confirm_leave, w=bw, h=ui.px(64),
                                      variant="danger", icon_name="log-out"))
        if mp.in_match() and host:
            self._spacer(menu, 12)
            self._button(menu, "Leave lobby", self.game.mp_confirm_leave, w=width, h=ui.px(56), variant="ghost",
                         icon_name="log-out")
        self._spacer(menu, 48)

    # ================================================================ surfaces and painters
    def _lobby_code_surface(self, width, height):
        mp = self.mp
        surf = pygame.Surface((width, height), pygame.SRCALPHA)
        ui.panel(surf, surf.get_rect(), fill=ui.SURFACE, border=ui.LINE, rad=ui.radius(14))
        pad = ui.px(24)
        cap = ui.body_font(ui.SIZE_CAPTION, bold=True)
        ui.draw_text(surf, "Lobby code", cap, ui.MUTED, (pad, ui.px(18)))
        code_f = ui.mono_font(ui.SIZE_H2, bold=True)
        ui.draw_text(surf, " ".join(mp.code or ""), code_f, ui.ACCENT, (pad, height - ui.px(16)), "bottomleft")

        q = mp.connection_quality()
        ping = mp.latency_ms()
        label = {"good": "Good connection", "fair": "Fair connection", "poor": "Weak connection",
                 "offline": "Reconnecting"}[q]
        small = ui.body_font(ui.SIZE_SMALL)
        r = ui.draw_text(surf, label, small, ui.TEXT, (width - pad, height // 2 - ui.px(12)), "midright")
        ic = ui.icon(QUALITY_ICON[q], ui.px(28), QUALITY_COLOR[q])
        if ic:
            surf.blit(ic, (r.left - ui.px(12) - ic.get_width(), height // 2 - ui.px(12) - ic.get_height() // 2))
        if ping is not None and q != "offline":
            ui.draw_text(surf, f"{int(ping)} ms", ui.mono_font(ui.SIZE_SMALL), ui.MUTED,
                         (width - pad, height // 2 + ui.px(16)), "midright")
        return surf

    def _waiting_surface(self, width, height):
        surf = pygame.Surface((width, height), pygame.SRCALPHA)
        ui.fill_rect(surf, ui.SURFACE_2, surf.get_rect(), ui.radius(10))
        ui.draw_text(surf, "Waiting for the host to start", ui.body_font(ui.SIZE_BODY, bold=True), ui.MUTED,
                     surf.get_rect().center, "center")
        return surf

    def _paint_player_row(self, surface, rect, d, hovered, focused, disabled):
        mp = self.game.mp
        p = mp.players.get(d["pid"])
        if p is None:
            return
        me = p["id"] == mp.user_id
        rad = ui.radius(12)
        ui.fill_rect(surface, ui.SURFACE_2 if hovered or me else ui.SURFACE, rect, rad)
        ui.fill_rect(surface, ui.LINE, rect, rad, width=max(1, ui.px(1.5)))
        if focused:
            ui.focus_ring(surface, rect, rad)
        if me:
            bar = pygame.Rect(rect.x, rect.y + ui.px(16), max(3, ui.px(4)), rect.height - ui.px(32))
            ui.fill_rect(surface, ui.ACCENT, bar, bar.width // 2)

        x = rect.x + ui.px(22)
        cy = rect.centery
        crown_s = ui.px(24)
        if p["id"] == mp.host_id:
            crown = ui.icon("crown", crown_s, ui.ACCENT)
            if crown:
                surface.blit(crown, (x, cy - crown_s // 2))
        x += crown_s + ui.px(14)
        name_f = ui.body_font(ui.SIZE_BODY, bold=True)
        name_r = ui.draw_text(surface, ui.ellipsize(p["name"], name_f, rect.width // 2), name_f,
                              ui.TEXT if p["connected"] else ui.DIM, (x, cy), "midleft")
        tag_f = ui.body_font(ui.SIZE_SMALL)
        tags = []
        if me:
            tags.append(("You", ui.MUTED))
        if p["id"] == mp.host_id:
            tags.append(("Host", ui.ACCENT))
        if not p["connected"]:
            tags.append(("Reconnecting", ui.FACE["orange"]))
        tx = name_r.right + ui.px(14)
        for text, color in tags:
            tx = ui.draw_text(surface, text, tag_f, color, (tx, cy), "midleft").right + ui.px(12)

        right = rect.right - ui.px(20)
        if d.get("manageable") and hovered:
            dots = pygame.Rect(right - ui.px(44), cy - ui.px(22), ui.px(44), ui.px(44))
            ui.fill_rect(surface, ui.SURFACE_3, dots, ui.radius(10))
            ic = ui.icon("ellipsis-vertical", ui.px(24), ui.TEXT)
            if ic:
                surface.blit(ic, ic.get_rect(center=dots.center))
            return
        q = "offline" if not p["connected"] else (mp.connection_quality() if me else _ping_quality(p["ping"]))
        ping = mp.latency_ms() if me else p["ping"]
        ic = ui.icon(QUALITY_ICON[q], ui.px(24), QUALITY_COLOR[q])
        if ic:
            surface.blit(ic, (right - ic.get_width(), cy - ic.get_height() // 2))
        if ping is not None and q != "offline":
            ui.draw_text(surface, f"{int(ping)} ms", ui.mono_font(ui.SIZE_SMALL), ui.MUTED,
                         (right - ui.px(36), cy), "midright")

    def _paint_mode_chip(self, surface, rect, d, hovered, focused, disabled):
        mode = d["mode"]
        selected = d.get("selected")
        color = ui.MODE_COLORS.get(mode, ui.ACCENT)
        rad = ui.radius(12)
        ui.fill_rect(surface, ui.SURFACE_3 if selected else ui.SURFACE_2 if hovered else ui.SURFACE, rect, rad)
        ui.fill_rect(surface, color if selected else ui.LINE, rect, rad, width=max(1, ui.px(2 if selected else 1.5)))
        if focused:
            ui.focus_ring(surface, rect, rad)
        # Icon above the name, so long names like Limited Moves fit narrow chips
        icon_s = ui.px(26)
        name_f = ui.body_font(ui.SIZE_SMALL, bold=True)
        name = ui.ellipsize(d["label"], name_f, rect.width - ui.px(16))
        top = rect.centery - (icon_s + ui.px(8) + name_f.get_height()) // 2
        ic = ui.mode_icon(mode, icon_s, None if selected or not disabled else ui.MUTED)
        if ic:
            surface.blit(ic, (rect.centerx - icon_s // 2, top))
        ui.draw_text(surface, name, name_f, ui.TEXT if selected or hovered else (205, 209, 216),
                     (rect.centerx, top + icon_s + ui.px(8)), "midtop")
