"""Tratamento de eventos de cada tela: menus, sliders, saguão e jogo."""

import pygame

from .constantes import (
    MAX_CARDS, MAX_PLAYERS, MIN_CARDS, SC_GAME, SC_HOST,
    SC_JOIN, SC_LOBBY, SC_MENU, SC_SOLO)
from .widgets import slider_value
from .entrada import FIELD_LIMITS, field_accepts


class EventosMixin:
    """Tratamento de eventos de cada tela: menus, sliders, saguão e jogo."""

    def handle_event(self, e):
        if self.handle_chat_event(e):
            return
        if e.type == pygame.QUIT:
            self.quit()
            return
        if self.confirm_exit:
            self.ev_confirm(e)
            return
        sc = self.screen_id
        if sc == SC_MENU:
            self.ev_menu(e)
        elif sc == SC_SOLO:
            self.ev_solo(e)
        elif sc == SC_HOST:
            self.ev_host(e)
        elif sc == SC_JOIN:
            self.ev_join(e)
        elif sc == SC_LOBBY:
            self.ev_lobby(e)
        elif sc == SC_GAME:
            self.ev_game(e)

    def sliders_here(self):
        """Sliders da tela atual: {nome: (rect, mínimo, máximo)}."""
        if self.screen_id == SC_SOLO:
            return self.solo_sliders
        if self.screen_id == SC_LOBBY and self.mode == "host" and self.lobby is not None:
            return self.lobby_sliders
        return {}

    def slider_value_now(self, name):
        if self.screen_id == SC_SOLO:
            return self.num_players if name == "players" else self.num_cards
        lob = self.lobby
        return lob["target"] if name == "players" else lob["cards"]

    def slider_set(self, name, v):
        if self.screen_id == SC_SOLO:
            if name == "players":
                self.num_players = v
            else:
                self.num_cards = v
        elif self.slider_vals.get(name) != v:
            self.link.tx({"t": name, "n": v})           # no saguão quem decide é o servidor
        self.slider_vals[name] = v

    def handle_slider(self, e):
        """Arrastar sliders (mouse ou dedo). Devolve True se o evento foi consumido."""
        sliders = self.sliders_here()
        if e.type == pygame.MOUSEBUTTONDOWN and getattr(e, "button", 1) == 1:
            for name, (rect, lo, hi) in sliders.items():
                if rect.inflate(0, 24).collidepoint(e.pos):
                    self.slider_drag = name
                    self.slider_vals[name] = self.slider_value_now(name)
                    self.slider_set(name, slider_value(rect, e.pos[0], lo, hi))
                    return True
            return False
        if self.slider_drag is not None and self.slider_drag in sliders:
            if e.type == pygame.MOUSEMOTION:
                rect, lo, hi = sliders[self.slider_drag]
                self.slider_set(self.slider_drag, slider_value(rect, e.pos[0], lo, hi))
                return True
            if e.type == pygame.MOUSEBUTTONUP:
                self.slider_drag = None
                return True
        elif e.type == pygame.MOUSEBUTTONUP:
            self.slider_drag = None
        return False

    @staticmethod
    def _click(e):
        return e.type == pygame.MOUSEBUTTONDOWN and e.button == 1

    @staticmethod
    def _key(e):
        return e.key if e.type == pygame.KEYDOWN else None

    def ev_menu(self, e):
        key = self._key(e)
        if key == pygame.K_ESCAPE:
            self.quit()
        elif key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            self.goto(SC_SOLO)
        elif self._click(e):
            b = self.menu_btns
            if b["solo"].collidepoint(e.pos):
                self.goto(SC_SOLO)
            elif b["host"].collidepoint(e.pos):
                self.goto(SC_HOST)
            elif b["join"].collidepoint(e.pos):
                self.goto(SC_JOIN)
            elif b["quit"].collidepoint(e.pos):
                self.quit()

    def ev_solo(self, e):
        if self.handle_slider(e):
            return
        key = self._key(e)
        if key == pygame.K_ESCAPE:
            self.goto(SC_MENU)
        elif key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            self.start_solo()
        elif key in (pygame.K_LEFT, pygame.K_RIGHT):
            self.num_players = max(2, min(MAX_PLAYERS, self.num_players + (1 if key == pygame.K_RIGHT else -1)))
        elif key in (pygame.K_DOWN, pygame.K_UP):
            self.num_cards = max(MIN_CARDS, min(MAX_CARDS, self.num_cards + (1 if key == pygame.K_UP else -1)))
        elif self._click(e):
            for i, rect in self.menu_skill_btns:
                if rect.collidepoint(e.pos):
                    self.skill_idx = i
            if self.btn_start.collidepoint(e.pos):
                self.start_solo()
            elif self.btn_back.collidepoint(e.pos):
                self.goto(SC_MENU)

    def handle_text(self, e, order):
        """Edição dos campos de texto.
        Devolve True se o evento foi consumido."""
        if self._click(e):
            for k in order:
                if self.field_rects[k].collidepoint(e.pos):
                    self.focus = k
            return False
        if e.type != pygame.KEYDOWN:
            return False
        k = self.focus
        if k not in order:
            k = self.focus = order[0]
        if e.key == pygame.K_TAB:
            self.focus = order[(order.index(k) + 1) % len(order)]
            return True
        if e.key == pygame.K_BACKSPACE:
            self.fields[k] = self.fields[k][:-1]
            return True
        ch = getattr(e, "unicode", "")
        if (isinstance(ch, str) and len(ch) == 1 and ch.isprintable()
                and field_accepts(k, ch) and len(self.fields[k]) < FIELD_LIMITS[k]):
            self.fields[k] += ch
            return True
        return False

    def ev_host(self, e):
        if self.handle_text(e, ("name", "port")):
            return
        key = self._key(e)
        if key == pygame.K_ESCAPE:
            self.goto(SC_MENU)
        elif key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            self.host_room()
        elif self._click(e):
            if self.btn_create.collidepoint(e.pos):
                self.host_room()
            elif self.btn_back_center.collidepoint(e.pos):
                self.goto(SC_MENU)

    def ev_join(self, e):
        if self.handle_text(e, ("name", "host", "port")):
            return
        key = self._key(e)
        if key == pygame.K_ESCAPE:
            self.drop_link()
            self.goto(SC_MENU)
        elif key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            self.join_room()
        elif self._click(e):
            if self.btn_connect.collidepoint(e.pos):
                self.join_room()
            elif self.btn_join_back.collidepoint(e.pos):
                self.drop_link()
                self.goto(SC_MENU)
            elif self.btn_search.collidepoint(e.pos):
                self.search_rooms()
            else:
                for room, rect in zip(self.found_rooms, self.room_rows):
                    if rect.collidepoint(e.pos):
                        self.fields["host"] = room["ip"]
                        self.fields["port"] = str(room["port"])

    def ev_lobby(self, e):
        key = self._key(e)
        lob = self.lobby
        if key == pygame.K_ESCAPE:
            self.leave_to_menu()
            return
        if lob is None:
            return
        is_host = self.mode == "host"
        if is_host and self.handle_slider(e):
            return
        if is_host and key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            self.link.tx({"t": "start"})
        elif self._click(e):
            if self.btn_lobby_leave.collidepoint(e.pos):
                self.leave_to_menu()
            elif is_host:
                if self.btn_lobby_start.collidepoint(e.pos):
                    self.link.tx({"t": "start"})
                elif self.btn_replace.collidepoint(e.pos):
                    self.link.tx({"t": "replace", "v": not self.lobby["replace"]})
                for i, rect in enumerate(self.lobby_skill_btns):
                    if rect.collidepoint(e.pos):
                        self.link.tx({"t": "skill", "idx": i})
                for i, row in enumerate(self.lobby_rows[:len(lob["players"])]):
                    if i > 0 and lob["players"][i]["kind"] == "human" \
                            and self.kick_rect(row).collidepoint(e.pos):
                        self.link.tx({"t": "kick", "seat": i})

    @staticmethod
    def kick_rect(row):
        return pygame.Rect(row.right - 56, row.y + 9, 44, 40)

    def ev_game(self, e):
        v = self.view
        if v is None:
            return
        phase = v["phase"]
        # Mão: arrastar para os lados rola; um clique rápido seleciona a carta.
        if e.type == pygame.MOUSEBUTTONDOWN:
            self.drag = None
        if (e.type == pygame.MOUSEBUTTONDOWN and e.button == 1 and phase != "over"
                and self.in_hand_zone(e.pos)):
            self.drag = {"x": e.pos[0], "scroll": self.hand_scroll, "moved": False}
            return
        if e.type == pygame.MOUSEMOTION and self.drag is not None:
            dx = e.pos[0] - self.drag["x"]
            if abs(dx) > 14:
                self.drag["moved"] = True
            if self.drag["moved"]:
                want = self.drag["scroll"] - dx
                self.hand_scroll = min(max(want, 0.0), self.hand_metrics()[2])
                if self.hand_scroll != want:              # bateu na ponta: reancora para voltar sem "folga"
                    self.drag["x"] = e.pos[0]
                    self.drag["scroll"] = self.hand_scroll
            return
        if e.type == pygame.MOUSEBUTTONUP and e.button == 1 and self.drag is not None:
            moved = self.drag["moved"]
            self.drag = None
            if not moved:
                if self.my_turn(v):
                    self.toggle_card_at(e.pos)
                elif phase == "reveal":
                    self.skip_reveal()
            return
        if e.type == getattr(pygame, "MOUSEWHEEL", -4):
            self.hand_scroll -= 90 * (getattr(e, "y", 0) or getattr(e, "x", 0))
            return
        click = self._click(e)
        key = self._key(e)
        if key == pygame.K_m or (click and phase != "over" and self.btn_exit.collidepoint(e.pos)):
            self.confirm_exit = True
            return
        enter = key in (pygame.K_RETURN, pygame.K_KP_ENTER)
        if self.my_turn(v):
            if key == pygame.K_ESCAPE or (click and self.selected
                                          and self.btn_clear.collidepoint(e.pos)):
                self.selected.clear()
            elif enter:
                self.human_play()
            elif click and self.btn_play.collidepoint(e.pos):
                self.human_play()
        elif phase == "challenge" and v["can_challenge"]:
            if key == pygame.K_d or (click and self.btn_call.collidepoint(e.pos)):
                self.link.tx({"t": "challenge"})
                v["can_challenge"] = False
            elif key in (pygame.K_SPACE, pygame.K_p) or (click and self.btn_pass.collidepoint(e.pos)):
                self.link.tx({"t": "pass"})
                v["can_challenge"] = False
                v["passed"] = True
        elif phase == "reveal":
            if click or enter or key == pygame.K_SPACE:
                self.skip_reveal()
        elif phase == "over":
            if enter or (click and self.btn_over_a.collidepoint(e.pos)):
                self.over_primary()
            elif click and self.btn_over_b.collidepoint(e.pos):
                self.leave_to_menu()

    def skip_reveal(self):
        if self.view_t > 0.5 and not self.skipped:
            self.link.tx({"t": "skip"})
            self.skipped = True

    def over_primary(self):
        if self.mode == "solo":
            self.start_solo()
        elif self.mode == "host":
            self.link.tx({"t": "rematch"})

    def ev_confirm(self, e):
        key = self._key(e)
        if key in (pygame.K_s, pygame.K_RETURN, pygame.K_KP_ENTER):
            self.leave_to_menu()
        elif key in (pygame.K_n, pygame.K_ESCAPE):
            self.confirm_exit = False
        elif self._click(e):
            if self.btn_yes.collidepoint(e.pos):
                self.leave_to_menu()
            elif self.btn_no.collidepoint(e.pos):
                self.confirm_exit = False

    def human_play(self):
        cards = [c for c in self.hand if c in self.selected]
        if not 1 <= len(cards) <= 4:
            return
        self.link.tx({"t": "play", "cards": [[c.rank, c.suit, c.deck] for c in cards]})
        self.selected.clear()

    def toggle_card_at(self, pos):
        idx = self.hit_test(pos)
        if idx is None:
            return
        card = self.hand[idx]
        if card in self.selected:
            self.selected.discard(card)
        elif len(self.selected) < 4:
            self.selected.add(card)
