"""Chat das partidas em rede (saguão e jogo)."""

import pygame
import time

from .constantes import CHAT_MAX, DIM, GOLD, SC_GAME, SC_LOBBY, WHITE
from .widgets import draw_text, wrap_text


class ChatMixin:
    """Chat das partidas em rede (saguão e jogo)."""

    def chat_available(self):
        return (self.mode in ("host", "client") and self.screen_id in (SC_LOBBY, SC_GAME)
                and self.link is not None and not self.confirm_exit)

    def chat_rect(self):
        if self.screen_id == SC_GAME:
            return pygame.Rect(978, 196, 272, 232)
        return pygame.Rect(250, 548, 690, 164)

    def chat_input_rect(self):
        r = self.chat_rect()
        return pygame.Rect(r.x + 8, r.bottom - 36, r.w - 16, 28)

    def start_chat(self):
        if not self.chat_available():
            return
        self.chat_typing = True
        self.focus = "chat"

    def stop_chat(self):
        self.chat_typing = False

    def send_chat(self):
        text = self.fields["chat"].strip()
        self.fields["chat"] = ""
        if text and self.link is not None:
            self.link.tx({"t": "chat", "text": text[:CHAT_MAX]})
        self.stop_chat()

    def chat_my_index(self):
        if self.screen_id == SC_GAME and self.view is not None:
            return self.view["you"]
        if self.lobby is not None:
            return self.lobby["you"]
        return -1

    def handle_chat_event(self, e):
        """Eventos do chat (antes do resto). Devolve True se consumiu o evento."""
        if not self.chat_available():
            if self.chat_typing:
                self.stop_chat()
            return False
        if self.chat_typing and e.type == pygame.KEYDOWN:
            key = e.key
            if key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                self.send_chat()
            elif key == pygame.K_ESCAPE:
                self.fields["chat"] = ""
                self.stop_chat()
            elif key == pygame.K_BACKSPACE:
                self.fields["chat"] = self.fields["chat"][:-1]
            else:
                ch = getattr(e, "unicode", "")
                if (isinstance(ch, str) and len(ch) == 1 and ch.isprintable()
                        and len(self.fields["chat"]) < CHAT_MAX):
                    self.fields["chat"] += ch
            return True
        if e.type == pygame.KEYDOWN:
            if e.key == pygame.K_t:
                self.start_chat()
                return True
            return False
        if e.type == pygame.MOUSEBUTTONDOWN and getattr(e, "button", 1) == 1:
            if self.chat_rect().collidepoint(e.pos):
                self.start_chat()
                return True
            if self.chat_typing:
                self.stop_chat()
        return False

    def draw_chat(self, s):
        if not self.chat_available() and not self.chat_typing:
            return
        if self.mode not in ("host", "client") or self.screen_id not in (SC_LOBBY, SC_GAME):
            return
        r = self.chat_rect()
        pygame.draw.rect(s, (10, 56, 38), r, border_radius=14)
        pygame.draw.rect(s, GOLD if self.chat_typing else (60, 125, 92), r,
                         width=3 if self.chat_typing else 2, border_radius=14)
        hint = "T: escrever"
        draw_text(s, "Chat", self.f_small, GOLD, (r.x + 12, r.y + 6))
        draw_text(s, hint, self.f_small, DIM, (r.right - 12, r.y + 6), "topright")
        line_h = 20
        inp = self.chat_input_rect()
        top = r.y + 32
        cap = max(1, (inp.y - 4 - top) // line_h)
        me = self.chat_my_index()
        lines = []
        for m in self.chat[-12:]:
            prefix = m["name"] + ": "
            wrapped = wrap_text(self.f_log, prefix + m["text"], r.w - 24)
            for i, w in enumerate(wrapped):
                lines.append((m["idx"] == me, i == 0, w))
        for i, (mine, first, text) in enumerate(lines[-cap:]):
            draw_text(s, text, self.f_log, GOLD if mine and first else WHITE,
                      (r.x + 12, top + i * line_h))
        pygame.draw.rect(s, (6, 40, 28), inp, border_radius=8)
        pygame.draw.rect(s, GOLD if self.chat_typing else (60, 125, 92), inp, width=1, border_radius=8)
        if self.chat_typing:
            text = self.fields["chat"] + ("|" if int(time.monotonic() * 2) % 2 == 0 else " ")
            while self.f_log.size(text)[0] > inp.w - 16 and len(text) > 1:
                text = text[1:]
            draw_text(s, text, self.f_log, WHITE, (inp.x + 8, inp.centery), "midleft")
        else:
            draw_text(s, "mensagem...", self.f_log, (120, 170, 145), (inp.x + 8, inp.centery), "midleft")
