"""Modal dialogs and the player action popover, drawn over the game and the menu.

Both take every input event while open (``handle_event`` returns True) and are drawn
by the game on top of everything with ``render_to_surface``.
"""
import time

import pygame

from src.ui import ui_style as ui


class Dialog:
    """A centered card with a title, a message and buttons. Notices opened while a
    dialog is showing wait in a queue."""

    def __init__(self):
        self.sound_manager = None
        self.active = False
        self._queue = []
        self._spec = None
        self.opened_at = 0.0
        self.button_rects = []
        self.hovered = None
        self.focused = 0
        self.keyboard_focus = False

    def open(self, title, body, buttons, cancel=0, accent=None):
        """buttons: [(label, variant, callback or None)]; ``cancel`` is the index Esc picks
        (None: Esc does nothing, one of the buttons must be chosen)."""
        spec = {"title": title, "body": body, "buttons": buttons, "cancel": cancel, "accent": accent}
        if self.active:
            self._queue.append(spec)
        else:
            self._show(spec)

    def confirm(self, title, body, confirm_label, on_confirm, variant="danger", cancel_label="Cancel"):
        self.open(title, body, [(cancel_label, "secondary", None), (confirm_label, variant, on_confirm)],
                  cancel=0, accent=ui.DANGER if variant == "danger" else ui.ACCENT)

    def notice(self, title, body, ok_label="OK"):
        self.open(title, body, [(ok_label, "primary", None)], cancel=0)

    def close(self):
        self.active = False
        self._spec = None
        self.hovered = None
        if self._queue:
            self._show(self._queue.pop(0))

    def _show(self, spec):
        self._spec = spec
        self.active = True
        self.opened_at = time.time()
        self.focused = len(spec["buttons"]) - 1
        self.keyboard_focus = False
        self.hovered = None
        self.button_rects = []

    def _activate(self, index):
        if self.sound_manager:
            self.sound_manager.play("menu_select")
        callback = self._spec["buttons"][index][2]
        self.close()
        if callback:
            callback()

    # ------------------------------------------------------------ input
    def handle_event(self, event):
        if not self.active:
            return False
        if event.type == pygame.MOUSEMOTION:
            self.keyboard_focus = False
            self.hovered = self._button_at(event.pos)
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            index = self._button_at(event.pos)
            if index is not None:
                self._activate(index)
        elif event.type == pygame.KEYDOWN:
            count = len(self._spec["buttons"])
            if event.key == pygame.K_ESCAPE:
                if self._spec["cancel"] is not None:
                    self._activate(self._spec["cancel"])
            elif event.key in (pygame.K_LEFT, pygame.K_RIGHT, pygame.K_TAB, pygame.K_UP, pygame.K_DOWN):
                if self.keyboard_focus:
                    step = -1 if event.key in (pygame.K_LEFT, pygame.K_UP) else 1
                    self.focused = (self.focused + step) % count
                self.keyboard_focus = True
            elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
                self._activate(self.focused)
        # Modal: nothing below gets input (F11 and quitting are handled before this)
        return event.type not in (pygame.QUIT,)

    def _button_at(self, pos):
        for i, rect in enumerate(self.button_rects):
            if rect.collidepoint(pos):
                return i
        return None

    def update_cursor(self, pos):
        hand = self._button_at(pos) is not None
        pygame.mouse.set_cursor(pygame.SYSTEM_CURSOR_HAND if hand else pygame.SYSTEM_CURSOR_ARROW)

    # ------------------------------------------------------------ drawing
    def render_to_surface(self, surface):
        if not self.active:
            return
        spec = self._spec
        w, h = surface.get_size()
        t = min(1.0, (time.time() - self.opened_at) / 0.2)
        ease = 1 - (1 - t) ** 3

        scrim = pygame.Surface((w, h), pygame.SRCALPHA)
        scrim.fill((*ui.BG, int(170 * ease)))
        surface.blit(scrim, (0, 0))

        pad = ui.px(44)
        card_w = min(ui.px(620), w - ui.px(48))
        inner = card_w - 2 * pad
        f_title = ui.display_font(ui.SIZE_H1)
        f_body = ui.body_font()
        title_lines = ui.wrap(spec["title"], f_title, inner)
        title_h = f_title.get_height() - ui.px(8)  # Bebas line box has room below the capitals
        lines = ui.wrap(spec["body"], f_body, inner)
        btn_h = ui.px(60)
        card_h = (pad + title_h * len(title_lines) + ui.px(12) + f_body.get_linesize() * len(lines)
                  + ui.px(32) + btn_h + pad)
        card = pygame.Rect(0, 0, card_w, card_h)
        card.center = (w // 2, h // 2 + int((1 - ease) * ui.px(20)))

        layer = pygame.Surface((w, h), pygame.SRCALPHA)
        ui.panel(layer, card, fill=ui.SURFACE, border=ui.LINE, rad=ui.radius(18))
        if spec.get("accent"):
            ui.fill_rect(layer, spec["accent"], (card.x + pad, card.y, ui.px(64), ui.px(5)), ui.px(2))
        x, y = card.x + pad, card.y + pad
        for line in title_lines:
            ui.draw_text(layer, line, f_title, ui.TEXT, (x, y - ui.px(4)))
            y += title_h
        y += ui.px(12)
        for line in lines:
            ui.draw_text(layer, line, f_body, ui.MUTED, (x, y))
            y += f_body.get_linesize()
        y += ui.px(32)

        buttons = spec["buttons"]
        gap = ui.px(16)
        bw = (inner - gap * (len(buttons) - 1)) // len(buttons)
        self.button_rects = []
        for i, (label, variant, _) in enumerate(buttons):
            rect = pygame.Rect(x + i * (bw + gap), y, bw, btn_h)
            self.button_rects.append(rect)
            ui.button(layer, rect, label, variant=variant, hovered=self.hovered == i,
                      focused=self.keyboard_focus and self.focused == i)
        layer.set_alpha(int(255 * ease))
        surface.blit(layer, (0, 0))


class ActionMenu:
    """Small popover of actions, anchored below a point (the three dots of a player row)."""

    def __init__(self):
        self.sound_manager = None
        self.active = False
        self.anchor = (0, 0)
        self.title = ""
        self.items = []          # (label, icon, color, callback)
        self.item_rects = []
        self.panel_rect = None
        self.hovered = None
        self.opened_at = 0.0

    def open(self, anchor_rect, title, items):
        self.active = True
        self.anchor = (anchor_rect.right, anchor_rect.bottom + ui.px(6))
        self.title = title
        self.items = items
        self.item_rects = []
        self.panel_rect = None
        self.hovered = None
        self.opened_at = time.time()

    def close(self):
        self.active = False
        self.hovered = None

    def handle_event(self, event):
        if not self.active:
            return False
        if event.type == pygame.MOUSEMOTION:
            self.hovered = self._item_at(event.pos)
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            index = self._item_at(event.pos)
            self.close()
            if index is not None:
                if self.sound_manager:
                    self.sound_manager.play("menu_select")
                self.items[index][3]()
        elif event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
            self.close()
        elif event.type == pygame.MOUSEBUTTONDOWN:
            self.close()
        return event.type in (pygame.MOUSEMOTION, pygame.MOUSEBUTTONDOWN, pygame.MOUSEBUTTONUP, pygame.KEYDOWN)

    def _item_at(self, pos):
        for i, rect in enumerate(self.item_rects):
            if rect.collidepoint(pos):
                return i
        return None

    def update_cursor(self, pos):
        hand = self._item_at(pos) is not None
        pygame.mouse.set_cursor(pygame.SYSTEM_CURSOR_HAND if hand else pygame.SYSTEM_CURSOR_ARROW)

    def render_to_surface(self, surface):
        if not self.active:
            return
        w, h = surface.get_size()
        f_title = ui.body_font(ui.SIZE_CAPTION, bold=True)
        f_item = ui.body_font(ui.SIZE_SMALL, bold=True)
        pad = ui.px(8)
        item_h = ui.px(48)
        icon_s = ui.px(22)
        text_w = max([ui.text_width(label, f_item) for label, *_ in self.items] + [ui.text_width(self.title, f_title)])
        pw = max(ui.px(240), text_w + icon_s + ui.px(56))
        title_h = f_title.get_linesize() + ui.px(14)
        ph = pad * 2 + title_h + item_h * len(self.items)
        x = min(max(0, self.anchor[0] - pw), w - pw - ui.px(8))
        y = self.anchor[1]
        if y + ph > h - ui.px(8):
            y = max(ui.px(8), self.anchor[1] - ph - ui.px(56))
        panel = pygame.Rect(x, y, pw, ph)
        self.panel_rect = panel

        t = min(1.0, (time.time() - self.opened_at) / 0.14)
        layer = pygame.Surface((pw, ph), pygame.SRCALPHA)
        ui.panel(layer, layer.get_rect(), fill=ui.SURFACE_2, border=ui.LINE, rad=ui.radius(12))
        ui.draw_text(layer, ui.ellipsize(self.title, f_title, pw - 2 * ui.px(16)), f_title, ui.MUTED,
                     (ui.px(16), pad + ui.px(8)))
        self.item_rects = []
        iy = pad + title_h
        for i, (label, icon_name, color, _) in enumerate(self.items):
            rect = pygame.Rect(pad, iy, pw - 2 * pad, item_h)
            if self.hovered == i:
                ui.fill_rect(layer, ui.SURFACE_3, rect, ui.radius(8))
            ic = ui.icon(icon_name, icon_s, color)
            if ic:
                layer.blit(ic, (rect.x + ui.px(12), rect.centery - icon_s // 2))
            ui.draw_text(layer, label, f_item, color, (rect.x + ui.px(12) + icon_s + ui.px(12), rect.centery), "midleft")
            self.item_rects.append(rect.move(x, y))
            iy += item_h
        layer.set_alpha(int(255 * (1 - (1 - t) ** 3)))
        surface.blit(layer, panel.topleft)
