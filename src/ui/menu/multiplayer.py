import pygame
import pyperclip
from pygame_menu.locals import ALIGN_LEFT, ALIGN_RIGHT, POSITION_CENTER

from src.managers.multiplayer_manager import (MAX_PLAYERS, MODES, CODE_ALPHABET, CODE_LENGTH, LOBBY_NAME_CHARS,
                                              LOBBY_NAME_MAX, clean_lobby_name)
from src.ui import ui_style as ui
from src.ui.menu.common import _batched, _first_arg

MAX_SHOWN = 30  # rows of the public lobby list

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
    mp_host_name = ""
    mp_host_public = False
    mp_host_error = None
    mp_search = ""
    mp_filter_mode = None       # only lobbies playing this mode, or None for all
    mp_sort_players = False
    mp_sort_ping = False
    _mp_page_sig = None
    _browser_page_sig = None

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

    def _mp_open_host_form(self):
        self.sound_manager.play("menu_select")
        self.mp_host_name = clean_lobby_name(f"{self.user_manager.get_username() or 'My'}'s lobby")
        self.mp_host_public = False
        self.mp_host_error = None
        self._build_host_page(self.host_lobby_menu)
        self._change_menu(self.host_lobby_menu)
        self._focus_input(self.host_lobby_menu, "mp_name_input")

    def _on_mp_host_name_change(self, value):
        self.mp_host_name = value

    def _mp_set_visibility(self, public):
        self.sound_manager.play("menu_select")
        self.mp_host_public = public
        self._build_host_page(self.host_lobby_menu)

    def _mp_host(self, *_):
        name = clean_lobby_name(self.mp_host_name)
        if not name:
            self.mp_host_error = "Enter a name with at least one letter or number."
            self._build_host_page(self.host_lobby_menu)
            self._focus_input(self.host_lobby_menu, "mp_name_input")
            return
        self.sound_manager.play("menu_select")
        self.mp_join_error = None
        self.mp.host(name, self.mp_host_public)
        self._build_multiplayer_page(self.multiplayer_menu)
        self._change_menu(self.multiplayer_menu)

    def _mp_back_to_multiplayer(self):
        self.sound_manager.play("menu_select")
        self.mp.browser.close()
        self._build_multiplayer_page(self.multiplayer_menu)
        self._change_menu(self.multiplayer_menu)

    def _mp_open_browser(self):
        self.sound_manager.play("menu_select")
        self.mp_search = ""
        self.mp_filter_mode, self.mp_sort_players, self.mp_sort_ping = None, False, False
        self.mp.browser.open(self.mp.user_id)
        self._browser_page_sig = self._browser_signature()
        self._build_browser_page(self.lobby_browser_menu)
        self._change_menu(self.lobby_browser_menu)
        self._focus_input(self.lobby_browser_menu, "mp_search_input")

    def _mp_refresh_browser(self):
        self.sound_manager.play("menu_select")
        self.mp.browser.refresh()

    def _on_mp_search_change(self, value):
        self.mp_search = value

    def _browser_signature(self):
        return (self.mp.browser.signature(), self.mp_search, self.mp_filter_mode, self.mp_sort_players,
                self.mp_sort_ping)

    def _mp_set_filter(self, mode):
        self.sound_manager.play("menu_select")
        self.mp_filter_mode = mode

    def _mp_toggle_sort(self, kind):
        self.sound_manager.play("menu_select")
        if kind == "players":
            self.mp_sort_players = not self.mp_sort_players
        else:
            self.mp_sort_ping = not self.mp_sort_ping

    def _mp_join_listed(self, code):
        """Join a lobby picked from the public list."""
        self.sound_manager.play("menu_select")
        self.mp_join_error = None
        self.mp.join(code)
        self._build_multiplayer_page(self.multiplayer_menu)
        self._change_menu(self.multiplayer_menu)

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
        return (mp.phase, mp.code, mp.name, mp.public, mp.host_id, mp.mode, mp.time_limit, mp.move_limit, players,
                mp.connection_quality(), self.game._mp_scramble_busy)

    def _mp_update_browser(self):
        """Rebuild the public lobby list when the lobbies or the search text changed, keeping the typing."""
        sig = self._browser_signature()
        if sig == self._browser_page_sig:
            return
        self._browser_page_sig = sig
        menu = self.lobby_browser_menu
        selected = menu.get_selected_widget()
        typing = selected is not None and selected.get_id() == "mp_search_input"
        self._build_browser_page(menu)
        if typing:
            self._focus_input(menu, "mp_search_input")
        self._update_hover(pygame.mouse.get_pos())

    def _mp_update_pages(self):
        current = self.current_menu
        if current is getattr(self, "lobby_browser_menu", None):
            self._mp_update_browser()
            return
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
        self._text(menu, "Create a private lobby for the players you share its code with, or a public one anyone "
                         "can find.", ui.body_font(ui.SIZE_SMALL), ui.MUTED)
        self._spacer(menu, 16)
        hosting = busy and mp.host_id == mp.user_id
        self._button(menu, "Creating the lobby" if hosting else "Host a lobby",
                     self._mp_open_host_form if not busy else None,
                     w=width, h=ui.px(64), variant="primary", icon_name="users", button_id="mp_host").readonly = busy

        self._section(menu, "Public lobbies")
        self._text(menu, "See the lobbies that other players opened to everyone and join one.",
                   ui.body_font(ui.SIZE_SMALL), ui.MUTED)
        self._spacer(menu, 16)
        self._button(menu, "Browse public lobbies", self._mp_open_browser if not busy else None, w=width,
                     h=ui.px(60), button_id="mp_browse").readonly = busy

        self._section(menu, "Join with a code")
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

    def _name_field(self, menu, width, default, input_id, onchange, onreturn=None):
        """A single line field for a lobby name (or the search for one). Only LOBBY_NAME_CHARS can be
        typed or pasted into it, and at most LOBBY_NAME_MAX of them."""
        field_h = ui.px(60)
        field = menu.add.frame_v(width, field_h, padding=0, background_color=ui.SURFACE_2,
                                 border_width=max(1, ui.px(1.5)), border_color=ui.LINE)
        field._pack_margin_warning = False
        text_input = menu.add.text_input(
            "", default=default, maxchar=LOBBY_NAME_MAX, textinput_id=input_id, onchange=onchange,
            onreturn=onreturn, valid_chars=list(LOBBY_NAME_CHARS), font_name=ui.FONT_BODY,
            font_size=ui.fs(ui.SIZE_BODY), font_color=ui.TEXT, input_underline="", copy_paste_enable=True,
            password=False)
        text_input._ui_ring_frame = field
        field.pack(menu.add.vertical_margin(max(0, (field_h - text_input.get_height()) // 2)))
        field.pack(text_input, align=ALIGN_LEFT, margin=(ui.px(16), 0))
        return text_input

    @_batched(_first_arg)
    def _build_host_page(self, menu):
        menu.clear()
        width = self.pages[menu]["width"]
        label_f = ui.body_font(ui.SIZE_SMALL, bold=True)
        small = ui.body_font(ui.SIZE_SMALL)
        self._surface(menu, self._text_surface("Host a lobby", ui.display_font(ui.SIZE_H1), ui.TEXT, width))
        self._spacer(menu, 6)
        self._text(menu, "Name your lobby and choose who can find it.", ui.body_font(), ui.MUTED)
        self._spacer(menu, 32)

        self._text(menu, "Lobby name", label_f, ui.TEXT)
        self._spacer(menu, 8)
        self._name_field(menu, width, self.mp_host_name, "mp_name_input", self._on_mp_host_name_change, self._mp_host)
        self._spacer(menu, 8)
        if self.mp_host_error:
            self._text(menu, self.mp_host_error, small, ui.DANGER)
        else:
            self._text(menu, f"Up to {LOBBY_NAME_MAX} letters, numbers and simple marks.", small, ui.MUTED)
        self._spacer(menu, 24)

        self._text(menu, "Who can join", label_f, ui.TEXT)
        self._spacer(menu, 8)
        gap = ui.px(16)
        card_w = (width - gap) // 2
        cards = menu.add.frame_h(width, ui.px(152), padding=0)
        cards._pack_margin_warning = False
        for i, (public, title, desc) in enumerate((
                (False, "Private", "Only players with the lobby code can join."),
                (True, "Public", "Listed for everyone in the public lobbies page."))):
            if i:
                cards.pack(menu.add.horizontal_margin(gap))
            cards.pack(self._custom_button(menu, title, lambda p=public: self._mp_set_visibility(p), card_w,
                                           ui.px(152), self._paint_visibility, desc=desc,
                                           selected=self.mp_host_public == public))
        self._spacer(menu, 40)

        bw = (width - gap) // 2
        frame = menu.add.frame_h(width, ui.px(60), padding=0)
        frame._pack_margin_warning = False
        frame.pack(self._button(menu, "Back", self._mp_back_to_multiplayer, w=bw, h=ui.px(60)))
        frame.pack(menu.add.horizontal_margin(gap))
        frame.pack(self._button(menu, "Create lobby", self._mp_host, w=bw, h=ui.px(60), variant="primary",
                                button_id="mp_create"))

    @_batched(_first_arg)
    def _build_browser_page(self, menu):
        menu.clear()
        width = self.pages[menu]["width"]
        browser = self.mp.browser
        shown = browser.search(self.mp_search, self.mp_filter_mode, self.mp_sort_players, self.mp_sort_ping)
        loading = not browser.loaded and not browser.offline
        self._spacer(menu, 24)
        self._text(menu, "Lobbies opened to everyone. Private lobbies can only be joined with their code.",
                   ui.body_font(), ui.MUTED)
        self._spacer(menu, 24)
        self._text(menu, "Search by lobby name", ui.body_font(ui.SIZE_SMALL, bold=True), ui.TEXT)
        self._spacer(menu, 8)
        self._name_field(menu, width, self.mp_search, "mp_search_input", self._on_mp_search_change)
        self._spacer(menu, 20)

        # Filter by difficulty, sort by players and ping
        label_f = ui.body_font(ui.SIZE_SMALL, bold=True)
        self._text(menu, "Difficulty", label_f, ui.TEXT)
        self._spacer(menu, 8)
        options = [(None, "All")] + [(m, self.game_modes[m]["name"]) for m in MODES]
        tab_gap = ui.px(8)
        tab_w = (width - tab_gap * (len(options) - 1)) // len(options)
        tabs = menu.add.frame_h(width, ui.px(48), padding=0)
        tabs._pack_margin_warning = False
        for i, (value, text) in enumerate(options):
            if i:
                tabs.pack(menu.add.horizontal_margin(tab_gap))
            tabs.pack(self._custom_button(menu, text, lambda v=value: self._mp_set_filter(v), tab_w, ui.px(48),
                                          self._paint_tab, selected=self.mp_filter_mode == value))
        self._spacer(menu, 16)
        self._text(menu, "Sort by", label_f, ui.TEXT)
        self._spacer(menu, 8)
        sort_w = (width - tab_gap) // 2
        sorts = menu.add.frame_h(width, ui.px(48), padding=0)
        sorts._pack_margin_warning = False
        for i, (kind, text, on) in enumerate((("players", "Most players", self.mp_sort_players),
                                              ("ping", "Lowest ping", self.mp_sort_ping))):
            if i:
                sorts.pack(menu.add.horizontal_margin(tab_gap))
            sorts.pack(self._custom_button(menu, text, lambda k=kind: self._mp_toggle_sort(k), sort_w, ui.px(48),
                                           self._paint_tab, selected=on))
        self._spacer(menu, 20)

        # Count (or state) on the left, refresh on the right
        if browser.offline:
            status = "Could not reach the server"
        elif loading:
            status = "Searching for lobbies"
        else:
            status = f"{len(shown)} public {'lobby' if len(shown) == 1 else 'lobbies'}"
        refresh_w, row_h = ui.px(170), ui.px(52)
        status_f = ui.body_font(ui.SIZE_BODY, bold=True)
        status_surf = pygame.Surface((width - refresh_w - ui.px(16), status_f.get_linesize()), pygame.SRCALPHA)
        ui.draw_text(status_surf, status, status_f, ui.DANGER if browser.offline else ui.TEXT,
                     (0, status_surf.get_height() // 2), "midleft")
        header = menu.add.frame_h(width, row_h, padding=0)
        header._pack_margin_warning = False
        header.pack(menu.add.surface(status_surf), align=ALIGN_LEFT, vertical_position=POSITION_CENTER)
        refresh = self._button(menu, "Refresh", self._mp_refresh_browser, w=refresh_w, h=row_h, button_id="mp_refresh")
        refresh.readonly = loading
        header.pack(refresh, align=ALIGN_RIGHT, vertical_position=POSITION_CENTER)
        self._spacer(menu, 16)

        small = ui.body_font(ui.SIZE_SMALL)
        for lobby in shown[:MAX_SHOWN]:
            row = self._custom_button(menu, lobby["name"], lambda c=lobby["code"]: self._mp_join_listed(c), width,
                                      ui.px(76), self._paint_lobby_row, lobby=lobby)
            row.readonly = lobby["players"] >= MAX_PLAYERS
            self._spacer(menu, 8)
        if len(shown) > MAX_SHOWN:
            self._text(menu, f"Showing the first {MAX_SHOWN}. Type in the search box to narrow the list.", small,
                       ui.MUTED)
        elif browser.offline:
            self._text(menu, "Check your connection, then press Refresh.", small, ui.MUTED)
        elif not loading and not shown:
            self._text(menu, "No lobby matches the search and filters." if browser.lobbies else
                       "No one has a public lobby open right now. Host one yourself, or press Refresh.", small,
                       ui.MUTED)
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
        if mp.name:
            name_r = ui.draw_text(surf, ui.ellipsize(mp.name, cap, width // 2), cap, ui.TEXT, (pad, ui.px(18)))
            ui.draw_text(surf, "Public lobby" if mp.public else "Private lobby", cap, ui.MUTED,
                         (name_r.right + ui.px(14), ui.px(18)))
        else:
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

    def _paint_visibility(self, surface, rect, d, hovered, focused, disabled):
        selected = d.get("selected")
        rad = ui.radius(12)
        ui.fill_rect(surface, ui.SURFACE_3 if selected else ui.SURFACE_2 if hovered else ui.SURFACE, rect, rad)
        ui.fill_rect(surface, ui.ACCENT if selected else ui.LINE, rect, rad, width=max(1, ui.px(2 if selected else 1.5)))
        if focused:
            ui.focus_ring(surface, rect, rad)
        pad = ui.px(22)
        title_f, desc_f = ui.display_font(ui.SIZE_H3), ui.body_font(ui.SIZE_SMALL)
        # The block is centered as if the description had two lines, so both cards line up
        block_h = title_f.get_linesize() + ui.px(6) + 2 * desc_f.get_linesize()
        top = rect.y + (rect.height - block_h) // 2
        ui.draw_text(surface, d["label"], title_f, ui.TEXT if selected or hovered else (205, 209, 216),
                     (rect.x + pad, top))
        y = top + title_f.get_linesize() + ui.px(6)
        for line in ui.wrap(d["desc"], desc_f, rect.width - 2 * pad)[:3]:
            ui.draw_text(surface, line, desc_f, ui.MUTED, (rect.x + pad, y))
            y += desc_f.get_linesize()

    def _paint_lobby_row(self, surface, rect, d, hovered, focused, disabled):
        lobby = d["lobby"]
        full = lobby["players"] >= MAX_PLAYERS
        rad = ui.radius(12)
        ui.fill_rect(surface, ui.SURFACE_2 if hovered else ui.SURFACE, rect, rad)
        ui.fill_rect(surface, ui.ACCENT if hovered else ui.LINE, rect, rad, width=max(1, ui.px(1.5)))
        if focused:
            ui.focus_ring(surface, rect, rad)
        x, right = rect.x + ui.px(22), rect.right - ui.px(22)

        # Right side: players, and the state or the join hint
        count = ui.draw_text(surface, f"{lobby['players']} / {MAX_PLAYERS}", ui.mono_font(ui.SIZE_BODY, bold=True),
                             ui.MUTED if full else ui.TEXT, (right, rect.centery), "midright")
        tag_f = ui.body_font(ui.SIZE_SMALL, bold=True)
        if full:
            tag, color = "Full", ui.DANGER
        elif lobby["state"] == "match":
            tag, color = "In match", ui.FACE["orange"]
        else:
            tag, color = ("Join", ui.ACCENT) if hovered else ("Open", ui.SUCCESS)
        tag_r = ui.draw_text(surface, tag, tag_f, color, (count.left - ui.px(24), rect.centery), "midright")

        text_w = tag_r.left - ui.px(24) - x
        name_f, host_f = ui.body_font(ui.SIZE_BODY, bold=True), ui.body_font(ui.SIZE_SMALL)
        ui.draw_text(surface, ui.ellipsize(lobby["name"], name_f, text_w), name_f, ui.DIM if full else ui.TEXT,
                     (x, rect.centery - ui.px(4)), "bottomleft")
        ping = "" if lobby["ping"] is None else f", {lobby['ping']} ms"
        info = f"{self.game_modes[lobby['mode']]['name']}, hosted by {lobby['host']}{ping}"
        ui.draw_text(surface, ui.ellipsize(info, host_f, text_w), host_f, ui.MUTED,
                     (x, rect.centery + ui.px(2)), "topleft")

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
