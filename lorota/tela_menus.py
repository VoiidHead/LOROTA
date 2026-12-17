"""Desenho do menu, das configurações, da tela de entrada e do saguão."""

import pygame
import time

from .constantes import DECK_SIZE, DIM, GOLD, H, RED_BAD, SKILLS, W, WHITE
from .widgets import draw_button, draw_slider, draw_text


class TelaMenusMixin:
    """Desenho do menu, das configurações, da tela de entrada e do saguão."""

    def draw_notice(self, s, pos, anchor="midtop"):
        if self.notice:
            color = RED_BAD if self.notice_err else GOLD
            draw_text(s, self.notice, self.f_small, color, pos, anchor)

    def draw_title(self, s, text):
        draw_text(s, text, self.f_big, GOLD, (W // 2, 60), "midtop", shadow=True)

    def draw_main_menu(self, s):
        mouse = self.mouse_pos()
        draw_text(s, "LOROTA", self.f_title, GOLD, (W // 2, 60), "midtop", shadow=True)
        self.draw_notice(s, (W // 2, 214))
        b = self.menu_btns
        draw_button(s, b["solo"], "Jogar contra bots", self.f_med, (40, 150, 80), True, mouse)
        draw_button(s, b["host"], "Criar sala (LAN)", self.f_med, (35, 110, 150), True, mouse)
        draw_button(s, b["join"], "Entrar em sala (LAN)", self.f_med, (35, 110, 150), True, mouse)
        draw_button(s, b["quit"], "Sair", self.f_txt, (110, 60, 60), True, mouse)

    def draw_solo(self, s):
        mouse = self.mouse_pos()
        self.draw_title(s, "Contra bots")
        n, d = self.num_players, self.num_decks
        draw_text(s, f"Jogadores: {n}   (você + {n - 1} {'bot' if n == 2 else 'bots'})",
                  self.f_med, WHITE, (W // 2, 132), "midtop")
        rect, lo, hi = self.solo_sliders["players"]
        draw_slider(s, rect, n, lo, hi)
        draw_text(s, str(lo), self.f_small, DIM, (rect.x + 18, rect.bottom + 6), "midtop")
        draw_text(s, str(hi), self.f_small, DIM, (rect.right - 18, rect.bottom + 6), "midtop")
        draw_text(s, f"Baralhos: {d}   ({d * DECK_SIZE} cartas, {2 * d} curingas)",
                  self.f_med, WHITE, (W // 2, 232), "midtop")
        rect, lo, hi = self.solo_sliders["decks"]
        draw_slider(s, rect, d, lo, hi)
        draw_text(s, str(lo), self.f_small, DIM, (rect.x + 18, rect.bottom + 6), "midtop")
        draw_text(s, str(hi), self.f_small, DIM, (rect.right - 18, rect.bottom + 6), "midtop")
        draw_text(s, "Dificuldade dos bots", self.f_med, WHITE, (W // 2, 340), "midtop")
        for i, rect in self.menu_skill_btns:
            color = (200, 140, 30) if i == self.skill_idx else (30, 90, 70)
            draw_button(s, rect, SKILLS[i][0], self.f_txt, color, True, mouse)
        draw_button(s, self.btn_start, "JOGAR", self.f_big, (40, 150, 80), True, mouse)
        draw_button(s, self.btn_back, "Voltar", self.f_txt, (110, 60, 60), True, mouse)
        draw_text(s, "Setas: jogadores e baralhos   |   ENTER: jogar   |   ESC: voltar",
                  self.f_small, (120, 170, 145), (W // 2, 676), "midtop")

    def draw_field(self, s, key, label):
        rect = self.field_rects[key]
        draw_text(s, label, self.f_small, DIM, (rect.x, rect.y - 26))
        focused = self.focus == key
        pygame.draw.rect(s, (8, 44, 30), rect, border_radius=10)
        pygame.draw.rect(s, GOLD if focused else (70, 140, 105), rect,
                         width=3 if focused else 2, border_radius=10)
        text = self.fields[key]
        font = self.fit_text(text + "|", rect.w - 28, [self.f_med, self.f_txt, self.f_small])
        if focused and int(time.monotonic() * 2) % 2 == 0:
            text += "|"
        draw_text(s, text, font, WHITE, (rect.x + 14, rect.centery), "midleft")

    def draw_host_setup(self, s):
        mouse = self.mouse_pos()
        self.draw_title(s, "Criar sala (LAN)")
        self.draw_field(s, "name", "Seu nome")
        self.draw_field(s, "port", "Porta da sala")
        self.draw_notice(s, (W // 2, 418))
        draw_button(s, self.btn_create, "CRIAR SALA", self.f_med, (40, 150, 80), True, mouse)
        draw_button(s, self.btn_back_center, "Voltar", self.f_txt, (110, 60, 60), True, mouse)
        hints = [
            "Todos precisam estar na mesma rede (Wi-Fi ou cabo).",
            "Se o Windows perguntar sobre o firewall, permita em \"Rede privada\".",
            "TAB troca de campo   |   ENTER cria a sala   |   ESC volta",
        ]
        for i, line in enumerate(hints):
            draw_text(s, line, self.f_small, DIM, (W // 2, 610 + i * 26), "midtop")

    def draw_join(self, s):
        mouse = self.mouse_pos()
        self.draw_title(s, "Entrar em sala (LAN)")
        self.draw_field(s, "name", "Seu nome")
        self.draw_field(s, "host", "IP do anfitrião (ex.: 192.168.0.12)")
        self.draw_field(s, "port", "Porta")
        self.draw_notice(s, (120, 424), "topleft")
        draw_button(s, self.btn_connect, "CONECTAR", self.f_med, (40, 150, 80), True, mouse)
        draw_button(s, self.btn_join_back, "Voltar", self.f_txt, (110, 60, 60), True, mouse)

        pygame.draw.rect(s, (10, 56, 38), self.rooms_box, border_radius=16)
        pygame.draw.rect(s, (60, 125, 92), self.rooms_box, width=2, border_radius=16)
        draw_text(s, "Salas encontradas na rede", self.f_small, GOLD,
                  (self.rooms_box.x + 16, self.rooms_box.y - 28))
        if not self.found_rooms:
            msg = "Procurando..." if self.searching else "Nenhuma sala encontrada. Digite o IP ao lado."
            draw_text(s, msg, self.f_small, DIM, self.rooms_box.center, "center")
        for room, rect in zip(self.found_rooms, self.room_rows):
            pygame.draw.rect(s, (22, 92, 66) if room["open"] else (40, 60, 52), rect, border_radius=10)
            selected = (self.fields["host"] == room["ip"]
                        and self.fields["port"] == str(room["port"]))
            pygame.draw.rect(s, GOLD if selected else (70, 140, 105), rect,
                             width=3 if selected else 1, border_radius=10)
            label = f"{room['room']}   {room['ip']}:{room['port']}"
            draw_text(s, label, self.f_txt, WHITE if room["open"] else DIM,
                      (rect.x + 14, rect.centery), "midleft")
            tag = f"{room['players']}/{room['max']}" + ("" if room["open"] else "  fechada")
            draw_text(s, tag, self.f_small, DIM, (rect.right - 14, rect.centery), "midright")
        label = "Procurando..." if self.searching else "Procurar de novo"
        draw_button(s, self.btn_search, label, self.f_txt, (35, 110, 150), not self.searching, mouse)

    def draw_lobby(self, s):
        mouse = self.mouse_pos()
        lob = self.lobby
        if lob is None:
            draw_text(s, "Entrando na sala...", self.f_big, WHITE, (W // 2, H // 2), "center")
            return
        is_host = self.mode == "host"
        self.draw_title(s, lob["room"])
        if is_host and lob["port"]:
            ips = lob["ips"] or ["127.0.0.1"]
            addr = "   ou   ".join(f"{ip}:{lob['port']}" for ip in ips[:2])
            draw_text(s, "Passe este endereço para os amigos:", self.f_small, DIM,
                      (W // 2, 118), "midtop")
            draw_text(s, addr, self.f_med, WHITE, (W // 2, 142), "midtop")
        elif not is_host:
            draw_text(s, "Você está na sala. Aguarde o anfitrião começar.", self.f_small, DIM,
                      (W // 2, 130), "midtop")
        players = lob["players"]
        tags = {"host": "anfitrião", "human": "jogador", "bot": "bot"}
        for i, row in enumerate(self.lobby_rows):
            if i >= len(players):
                pygame.draw.rect(s, (40, 100, 75), row, width=1, border_radius=14)
                continue
            pygame.draw.rect(s, (10, 56, 38), row, border_radius=14)
            p = players[i]
            pygame.draw.rect(s, GOLD if i == lob["you"] else (60, 125, 92), row,
                             width=3 if i == lob["you"] else 2, border_radius=14)
            name = p["name"] + ("  (você)" if i == lob["you"] else "")
            font = self.fit_text(name, 230, [self.f_txt, self.f_small])
            draw_text(s, name, font, WHITE, (row.x + 18, row.centery), "midleft")
            kickable = is_host and i > 0 and p["kind"] == "human"
            right = row.right - (68 if kickable else 18)
            draw_text(s, tags.get(p["kind"], ""), self.f_small, DIM, (right, row.centery), "midright")
            if kickable:
                draw_button(s, self.kick_rect(row), "x", self.f_med, (150, 50, 50), True, mouse)

        draw_button(s, self.btn_lobby_leave, "Sair", self.f_txt, (110, 60, 60), True, mouse)
        n, d = lob["target"], lob["decks"]
        if is_host:
            if self.slider_drag is None:
                self.slider_vals["players"], self.slider_vals["decks"] = n, d
            n = self.slider_vals.get("players", n)
            d = self.slider_vals.get("decks", d)
            draw_text(s, f"Jogadores: {n}", self.f_med, WHITE, (960, 178))
            rect, lo, hi = self.lobby_sliders["players"]
            draw_slider(s, rect, n, lo, hi)
            draw_text(s, f"Baralhos: {d}  ({d * DECK_SIZE} cartas)", self.f_med, WHITE, (960, 258))
            rect, lo, hi = self.lobby_sliders["decks"]
            draw_slider(s, rect, d, lo, hi)
            draw_text(s, "Dificuldade dos bots", self.f_small, DIM, (960, 344))
            for i, rect in enumerate(self.lobby_skill_btns):
                color = (200, 140, 30) if i == lob["skill"] else (30, 90, 70)
                draw_button(s, rect, SKILLS[i][0], self.f_txt, color, True, mouse)
            draw_button(s, self.btn_replace,
                        "Quem sair: um bot assume" if lob["replace"] else "Quem sair: é eliminado",
                        self.f_small, (30, 90, 70) if lob["replace"] else (150, 90, 40), True, mouse)
            draw_button(s, self.btn_lobby_start, "INICIAR", self.f_big, (40, 150, 80),
                        len(players) >= 2, mouse)
            humans = sum(1 for p in players if p["kind"] != "bot")
            draw_text(s, f"{humans} humano{'' if humans == 1 else 's'}, {len(players) - humans} bot"
                      f"{'' if len(players) - humans == 1 else 's'}", self.f_small, DIM,
                      (1100, 556), "midtop")
        else:
            draw_text(s, f"Jogadores: {n}", self.f_med, WHITE, (960, 190))
            draw_text(s, f"Baralhos: {d}  ({d * DECK_SIZE} cartas)", self.f_med, WHITE, (960, 236))
            draw_text(s, "Dificuldade: " + SKILLS[lob["skill"]][0], self.f_txt, DIM, (960, 288))
            draw_text(s, "Quem sair: " + ("um bot assume" if lob["replace"] else "é eliminado"),
                      self.f_txt, DIM, (960, 328))
            draw_text(s, "Aguardando o anfitrião iniciar a partida...", self.f_med, GOLD,
                      (960, 600))
