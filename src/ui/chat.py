"""Lobby chat: recent messages and an input field in the bottom left corner.

Emoji are drawn with the Windows color emoji font; type them with Win + . or paste them,
and a few text emoticons such as :) and <3 turn into emoji when the message is sent.
"""
import os
import time

import pygame
import pyperclip

from src.managers.multiplayer_manager import CHAT_MAX_LENGTH
from src.ui import ui_style as ui

EMOJI_FONT = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", "seguiemj.ttf")
EMOTICONS = {":)": "\U0001F642", ":D": "\U0001F604", ";)": "\U0001F609", ":(": "\U0001F641",
             ":P": "\U0001F61B", ":p": "\U0001F61B", ":O": "\U0001F62E", ":o": "\U0001F62E",
             "<3": "\u2764\ufe0f", "xD": "\U0001F606", "XD": "\U0001F606"}
SHOW_FOR = 10.0      # seconds a new message stays visible while the chat is closed
FADE = 1.0           # seconds of its fade out
CLOSED_LINES = 5     # newest messages shown while closed
REF = ui.SIZE_SMALL  # type size of the messages


# ---------------------------------------------------------------- text with emoji
def _is_emoji(ch):
    # Open Sans covers the Latin, Greek and Cyrillic text and the usual punctuation below U+2190
    return ord(ch) >= 0x2190 or ch == "\u200d"


def _runs(text):
    """Split text into (run, is_emoji) pieces."""
    runs = []
    for ch in text:
        emoji = _is_emoji(ch)
        if runs and runs[-1][1] == emoji:
            runs[-1][0] += ch
        else:
            runs.append([ch, emoji])
    return runs


def _fonts(bold=False):
    return ui.body_font(REF, bold=bold), ui.font(EMOJI_FONT, ui.fs(REF))


def text_width(text, bold=False):
    body, emoji = _fonts(bold)
    return sum((emoji if is_emoji else body).size(run)[0] for run, is_emoji in _runs(text))


def render(text, color, bold=False):
    """One line of text with color emoji, as tall as a line of the body font."""
    body, emoji = _fonts(bold)
    pieces = [(emoji if is_emoji else body).render(run, True, color) for run, is_emoji in _runs(text)]
    h = body.get_height()
    surf = pygame.Surface((max(1, sum(p.get_width() for p in pieces)), h), pygame.SRCALPHA)
    x = 0
    for p in pieces:
        surf.blit(p, (x, (h - p.get_height()) // 2))
        x += p.get_width()
    return surf


def wrap(text, first_width, width):
    """Word wrap; the first line can be shorter (it follows the name). Long words are cut."""
    lines, line, limit = [], "", first_width
    for word in text.split(" "):
        candidate = f"{line} {word}" if line else word
        if text_width(candidate) <= limit:
            line = candidate
            continue
        if line:
            lines.append(line)
            line, limit = "", width
        while len(word) > 1 and text_width(word) > limit:
            cut = len(word) - 1
            while cut > 1 and text_width(word[:cut]) > limit:
                cut -= 1
            lines.append(word[:cut])
            word, limit = word[cut:], width
        line = word
    lines.append(line)
    return lines


class ChatBox:
    """Takes keyboard input while open; ``on_send`` gets each message. ``wait`` gives the
    seconds left of the rate limit: until then Enter keeps the draft and a countdown shows."""

    def __init__(self, on_send, wait):
        self.on_send = on_send
        self.wait = wait
        self.active = False
        self.text = ""
        self.caret = 0           # insertion point, between characters of ``text``
        self.anchor = None       # the other end of the selection (None: nothing selected)
        self.scroll = 0          # messages hidden below, scrolled back with the wheel
        self.opened_at = 0.0
        self.rect = None         # screen rects of the last drawn box and its input field
        self.input_rect = None
        self._blocks = {}        # rendered messages
        self._input_local = None
        self._view = 0           # pixels of a long draft scrolled out to the left
        self._drag = False       # the mouse is selecting text
        self._last_click = 0.0

    def open(self):
        if not self.active:
            self.active = True
            self.scroll = 0
            self.opened_at = time.time()

    def hide(self):
        self.active = False
        self._drag = False
        self.rect = self.input_rect = None

    # ------------------------------------------------------------ input
    def handle_event(self, event):
        """Returns True if the event was for the chat."""
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            if self.input_rect and self.input_rect.collidepoint(event.pos):
                self.open()
                self._click(event.pos[0])
                return True
            inside = bool(self.rect and self.rect.collidepoint(event.pos))
            if not inside:
                self.active = False  # a click elsewhere goes on to the game
                self._drag = False
            return self.active and inside
        if self._drag and event.type == pygame.MOUSEMOTION:
            self.caret = self._index_at(event.pos[0])
            self._touch()
            return True
        if self._drag and event.type == pygame.MOUSEBUTTONUP and event.button == 1:
            self._drag = False
            return True
        if not self.active:
            return False
        if event.type == pygame.TEXTINPUT:
            self._insert(event.text)
        elif event.type == pygame.KEYDOWN:
            self._key(event)
        elif event.type == pygame.MOUSEWHEEL:
            if not (self.rect and self.rect.collidepoint(pygame.mouse.get_pos())):
                return False
            self.scroll = max(0, self.scroll + event.y)
        elif event.type in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEBUTTONUP) and event.button in (4, 5):
            return bool(self.rect and self.rect.collidepoint(event.pos))  # the wheel, handled above
        elif event.type != pygame.KEYUP:
            return False
        return True

    def _key(self, event):
        ctrl, shift = event.mod & pygame.KMOD_CTRL, event.mod & pygame.KMOD_SHIFT
        key, sel, n = event.key, self._selection(), len(self.text)
        if key == pygame.K_ESCAPE:
            self.text, self.caret, self.anchor = "", 0, None
            self.active = False
        elif key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            self._send()
        elif key == pygame.K_LEFT:
            if sel and not shift:
                self._move(sel[0], False)  # a selection collapses to its left end
            else:
                self._move(self._word_left(self.caret) if ctrl else self._prev(self.caret), shift)
        elif key == pygame.K_RIGHT:
            if sel and not shift:
                self._move(sel[1], False)
            else:
                self._move(self._word_right(self.caret) if ctrl else self._next(self.caret), shift)
        elif key == pygame.K_HOME:
            self._move(0, shift)
        elif key == pygame.K_END:
            self._move(n, shift)
        elif key == pygame.K_BACKSPACE:
            self._delete(*(sel or (self._word_left(self.caret) if ctrl else self._prev(self.caret), self.caret)))
        elif key == pygame.K_DELETE:
            self._delete(*(sel or (self.caret, self._word_right(self.caret) if ctrl else self._next(self.caret))))
        elif ctrl and key == pygame.K_a:
            self.anchor, self.caret = 0, n
        elif ctrl and key in (pygame.K_c, pygame.K_x) and sel:
            try:
                pyperclip.copy(self.text[sel[0]:sel[1]])
            except Exception:
                pass
            if key == pygame.K_x:
                self._delete(*sel)
        elif ctrl and key == pygame.K_v:
            try:
                self._insert(pyperclip.paste() or "")
            except Exception:
                pass
        self._touch()

    # Moving over whole emoji: one can be several characters (joiners, selectors, skin tones)
    @staticmethod
    def _joins(ch):
        return ch in "\u200d\ufe0f" or "\U0001F3FB" <= ch <= "\U0001F3FF"

    def _next(self, i):
        n = len(self.text)
        if i >= n:
            return n
        i += 1
        while i < n and (self._joins(self.text[i]) or self.text[i - 1] == "\u200d"):
            i += 1
        return i

    def _prev(self, i):
        if i <= 0:
            return 0
        i -= 1
        while i > 0 and (self._joins(self.text[i]) or self.text[i - 1] == "\u200d"):
            i -= 1
        return i

    def _word_left(self, i):
        while i > 0 and self.text[i - 1] == " ":
            i -= 1
        while i > 0 and self.text[i - 1] != " ":
            i -= 1
        return i

    def _word_right(self, i):
        n = len(self.text)
        while i < n and self.text[i] != " ":
            i += 1
        while i < n and self.text[i] == " ":
            i += 1
        return i

    def _selection(self):
        """(start, end) of the selected text, or None."""
        if self.anchor is None or self.anchor == self.caret:
            return None
        return min(self.anchor, self.caret), max(self.anchor, self.caret)

    def _move(self, to, extend):
        """Move the caret; with ``extend`` the text between the old and new place gets selected."""
        if extend:
            if self.anchor is None:
                self.anchor = self.caret
        else:
            self.anchor = None
        self.caret = to

    def _delete(self, start, end):
        start, end = min(start, end), max(start, end)
        self.text = self.text[:start] + self.text[end:]
        self.caret, self.anchor = start, None

    def _touch(self):
        self.opened_at = time.time()  # the caret is shown while the player is working with it

    def _index_at(self, x):
        """The caret position nearest to a screen x in the input field."""
        if not self.input_rect:
            return self.caret
        rel = x - self.input_rect.x - ui.px(14) + self._view
        best, best_d, i = 0, None, 0
        while True:
            d = abs(text_width(self.text[:i]) - rel)
            if best_d is None or d < best_d:
                best, best_d = i, d
            if i >= len(self.text):
                return best
            i = self._next(i)

    def _click(self, x):
        """A click puts the caret there and starts a drag selection; a double click selects the word."""
        now = time.time()
        i = self._index_at(x)
        if now - self._last_click < 0.4 and self.text:
            lo, hi = i, i
            while lo > 0 and self.text[lo - 1] != " ":
                lo -= 1
            while hi < len(self.text) and self.text[hi] != " ":
                hi += 1
            self.anchor, self.caret, self._drag = lo, hi, False
        else:
            self.anchor, self.caret, self._drag = i, i, True  # a drag from here selects
        self._last_click = now
        self._touch()

    def _insert(self, text):
        text = "".join(ch for ch in text.replace("\n", " ") if ch.isprintable() or ch in "\u200d\ufe0f")
        sel = self._selection()
        if sel:
            self._delete(*sel)
        text = text[:max(0, CHAT_MAX_LENGTH - len(self.text))]
        self.text = self.text[:self.caret] + text + self.text[self.caret:]
        self.caret += len(text)

    def _send(self):
        if self.text.strip() and self.wait() > 0:
            return  # rate limited: the draft stays until the countdown ends
        text = " ".join(EMOTICONS.get(word, word) for word in self.text.split())
        self.text, self.caret, self.anchor = "", 0, None
        self.active = False
        if text:
            self.on_send(text)

    # ------------------------------------------------------------ drawing
    def _block(self, msg, mine, width):
        """A message: the name, then the text wrapped under it."""
        key = (msg["at"], msg["id"], msg["text"], width, ui.scale())
        surf = self._blocks.get(key)
        if surf is not None:
            return surf
        name = render(msg["name"], ui.ACCENT if mine else ui.MUTED, bold=True)
        gap = ui.px(8)
        lines = wrap(msg["text"], width - name.get_width() - gap, width)
        line_h = ui.body_font(REF).get_linesize()
        surf = pygame.Surface((width, name.get_height() + line_h * (len(lines) - 1)), pygame.SRCALPHA)
        surf.blit(name, (0, 0))
        for i, line in enumerate(lines):
            surf.blit(render(line, ui.TEXT), (name.get_width() + gap if i == 0 else 0, i * line_h))
        if len(self._blocks) > 200:
            self._blocks.clear()
        self._blocks[key] = surf
        return surf

    def render(self, messages, my_id, width):
        """The chat as a surface ``width`` wide; place it with ``place``."""
        now = time.time()
        pad = ui.px(14)
        gap = ui.px(8)
        input_h = ui.px(46)
        inner = width - pad * 2

        if self.active:
            self.scroll = min(self.scroll, max(0, len(messages) - 1))
            visible = messages[:len(messages) - self.scroll]
            blocks, used = [], 0
            for msg in reversed(visible):
                block = self._block(msg, msg["id"] == my_id, inner)
                if blocks and used + block.get_height() + gap > ui.px(300):
                    break
                blocks.insert(0, block)
                used += block.get_height() + gap
            wait = self.wait()
            small = ui.body_font(ui.SIZE_CAPTION)
            notice_h = small.get_linesize() + gap if wait > 0 else 0
            height = pad + used + notice_h + input_h + pad
            surf = pygame.Surface((width, height), pygame.SRCALPHA)
            ui.panel(surf, surf.get_rect(), fill=(*ui.SURFACE, 235), border=ui.LINE, rad=ui.radius(14))
            y = pad
            for block in blocks:
                surf.blit(block, (pad, y))
                y += block.get_height() + gap
            if not messages:
                ui.draw_text(surf, "No messages yet", ui.body_font(REF), ui.DIM, (pad, pad))
            field = pygame.Rect(pad, height - pad - input_h, inner, input_h)
            if wait > 0:
                ui.draw_text(surf, f"You are sending messages too quickly. Wait {int(wait) + 1} s", small,
                             ui.FACE["orange"], (pad, field.y - gap), "bottomleft")
            self._draw_field(surf, field, now, wait > 0)
            self._input_local = field
            return surf

        # Closed: the newest messages fade out over the game, above a quiet hint
        recent = [m for m in messages[-CLOSED_LINES:] if now - m["at"] < SHOW_FOR]
        cards = []
        for msg in recent:
            block = self._block(msg, msg["id"] == my_id, inner)
            card = pygame.Surface((width, block.get_height() + gap * 2), pygame.SRCALPHA)
            ui.fill_rect(card, (*ui.SURFACE, 215), card.get_rect(), ui.radius(10))
            card.blit(block, (pad, gap))
            left = SHOW_FOR - (now - msg["at"])
            if left < FADE:
                card.set_alpha(int(255 * left / FADE))
            cards.append(card)
        hint_h = ui.px(40)
        height = sum(c.get_height() + ui.px(6) for c in cards) + hint_h
        surf = pygame.Surface((width, height), pygame.SRCALPHA)
        y = 0
        for card in cards:
            surf.blit(card, (0, y))
            y += card.get_height() + ui.px(6)
        hint = pygame.Rect(0, height - hint_h, width, hint_h)
        ui.fill_rect(surf, (*ui.SURFACE, 200), hint, ui.radius(10))
        small = ui.body_font(ui.SIZE_CAPTION)
        cap = ui.mono_font(ui.SIZE_CAPTION, bold=True)
        key_h = cap.get_height() + ui.px(10)
        key_w = ui.keycap(surf, pad, hint.centery - key_h // 2, "Enter", cap)
        ui.draw_text(surf, "to chat", small, ui.MUTED, (pad + key_w + ui.px(10), hint.centery), "midleft")
        self._input_local = hint
        return surf

    def _draw_field(self, surf, field, now, limited=False):
        rad = ui.radius(10)
        ui.fill_rect(surf, ui.SURFACE_2, field, rad)
        ui.fill_rect(surf, ui.FACE["orange"] if limited else ui.ACCENT, field, rad, width=max(1, ui.px(1.5)))
        tx = field.x + ui.px(14)
        room = field.width - ui.px(28)
        caret_px = text_width(self.text[:self.caret])
        total = text_width(self.text)
        # Scroll a long draft so that the caret stays in view
        if caret_px - self._view > room:
            self._view = caret_px - room
        self._view = max(0, min(self._view, caret_px, max(0, total - room + 2)))
        h = ui.body_font(REF).get_height()
        sel = self._selection()
        if sel:
            x0 = max(0, text_width(self.text[:sel[0]]) - self._view)
            x1 = min(room, text_width(self.text[:sel[1]]) - self._view)
            if x1 > x0:
                mark = pygame.Surface((x1 - x0, h), pygame.SRCALPHA)
                mark.fill((*ui.ACCENT, 90))
                surf.blit(mark, (tx + x0, field.centery - h // 2))
        if self.text:
            text = render(self.text, ui.TEXT)
            shown = pygame.Rect(self._view, 0, min(room, text.get_width() - self._view), text.get_height())
            surf.blit(text, (tx, field.centery - text.get_height() // 2), area=shown)
        else:
            ui.draw_text(surf, "Type a message", ui.body_font(REF), ui.DIM, (tx, field.centery), "midleft")
        if not sel and int((now - self.opened_at) * 2) % 2 == 0:
            caret_x = tx + caret_px - self._view
            pygame.draw.line(surf, ui.TEXT, (caret_x + 1, field.centery - h // 2 + ui.px(3)),
                             (caret_x + 1, field.centery + h // 2 - ui.px(3)), max(1, ui.px(2)))

    def place(self, x, y, size):
        """Where the last rendered surface was drawn on screen."""
        self.rect = pygame.Rect((x, y), size)
        self.input_rect = self._input_local.move(x, y) if self._input_local else None
