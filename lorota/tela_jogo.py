"""Desenho da partida: oponentes, mesa, mão, botões e fim de jogo."""

import pygame

from .constantes import (
    CARD_H, CARD_W, DIM, GOLD,
    GREEN_OK, H, INK, JOKER_RANK,
    RANK_NAMES, RANK_PL, RANK_SG, RED_BAD,
    SC_LOBBY, W, WHITE)
from .textos import cartas, claim_text
from .regras import Card
from .widgets import draw_button, draw_text


PILE_OFFSETS = [(0, 0), (3, -2), (-2, 3), (2, 2), (-3, -1),
                (1, -3), (4, 1), (-1, 4), (3, 3), (-4, 2)]


class TelaJogoMixin:
    """Desenho da partida: oponentes, mesa, mão, botões e fim de jogo."""

    def draw_game(self, s):
        v = self.view
        if v is None:
            draw_text(s, "Carregando...", self.f_big, WHITE, (W // 2, H // 2), "center")
            return
        self.draw_opponents(s, v)
        self.draw_center(s, v)
        self.draw_log(s, v)
        self.draw_status(s, v)
        self.draw_hand(s, v)
        self.draw_game_buttons(s, v)
        if v["phase"] == "over":
            self.draw_game_over(s, v)

    def draw_opponents(self, s, v):
        n = len(v["players"])
        others = [(v["you"] + 1 + j) % n for j in range(n - 1)]
        k = len(others)
        if k > 4:                                     # 5+ oponentes: painéis compactos em 2 fileiras
            per_row = (k + 1) // 2
            left, right = 140, W - 20
            for r, row in enumerate((others[:per_row], others[per_row:])):
                slot = (right - left) / float(len(row))
                pw = int(min(210, slot - 10))
                for j, idx in enumerate(row):
                    cx = int(left + slot * (j + 0.5))
                    panel = pygame.Rect(0, 0, pw, 80)
                    panel.midtop = (cx, 10 + r * 88)
                    active = v["current"] == idx and v["phase"] != "over"
                    pygame.draw.rect(s, (10, 56, 38), panel, border_radius=14)
                    pygame.draw.rect(s, GOLD if active else (60, 125, 92), panel,
                                     width=4 if active else 2, border_radius=14)
                    name = self.pname(idx)
                    font = self.fit_text(name, pw - 18, [self.f_txt, self.f_small])
                    draw_text(s, name, font, WHITE, (cx, panel.y + 8), "midtop")
                    draw_text(s, "eliminado" if v["players"][idx].get("out") else cartas(v["players"][idx]["count"]), self.f_small, DIM,
                              (cx, panel.y + 36), "midtop")
                    if v["phase"] == "think" and v["current"] == idx:
                        dots = "." * (int((v["elapsed"] + self.view_t) * 3) % 4)
                        draw_text(s, "pensando" + dots, self.f_small, GOLD, (cx, panel.y + 56), "midtop")
            return
        for j, idx in enumerate(others):
            p = v["players"][idx]
            cx = int(W * (j + 1) / (k + 1))
            panel = pygame.Rect(0, 0, 230, 120)
            panel.midtop = (cx, 30)
            active = v["current"] == idx and v["phase"] != "over"
            pygame.draw.rect(s, (10, 56, 38), panel, border_radius=16)
            pygame.draw.rect(s, GOLD if active else (60, 125, 92), panel,
                             width=4 if active else 2, border_radius=16)
            name = self.pname(idx)
            font = self.fit_text(name, 206, [self.f_med, self.f_txt, self.f_small])
            draw_text(s, name, font, WHITE, (cx, 38), "midtop")
            draw_text(s, "eliminado" if p.get("out") else cartas(p["count"]), self.f_txt, DIM, (cx, 72), "midtop")
            m = min(p["count"], 8)
            if m:
                total = 34 + 14 * (m - 1)
                x0 = cx - total // 2
                for i in range(m):
                    s.blit(self.art.small_back, (x0 + 14 * i, 96))
            if v["phase"] == "think" and v["current"] == idx:
                dots = "." * (int((v["elapsed"] + self.view_t) * 3) % 4)
                draw_text(s, "pensando" + dots, self.f_small, GOLD, (cx, 154), "midtop")

    def draw_center(self, s, v):
        cx = W // 2
        top = 215
        last = v["last"]

        # pilha
        pile_n = v["pile"] - (last["n"] if last else 0)
        pile_x = cx - 280
        if pile_n > 0:
            for i in range(min(pile_n, 10)):
                ox, oy = PILE_OFFSETS[i]
                s.blit(self.art.back, (pile_x + ox, top + oy))
            label = f"Pilha: {pile_n}"
        else:
            pygame.draw.rect(s, (60, 130, 95), (pile_x, top, CARD_W, CARD_H),
                             width=2, border_radius=9)
            label = "Pilha vazia"
        draw_text(s, label, self.f_txt, WHITE, (pile_x + CARD_W // 2, top + CARD_H + 12), "midtop")

        # carta da vez
        rp = pygame.Rect(0, 0, 112, 150)
        rp.midtop = (cx + 260, top)
        draw_text(s, "Carta da vez", self.f_txt, DIM, (cx + 260, top - 30), "midtop")
        pygame.draw.rect(s, (250, 240, 190), rp, border_radius=16)
        pygame.draw.rect(s, GOLD, rp, width=4, border_radius=16)
        draw_text(s, RANK_NAMES[v["rank"]], self.f_rank_big, INK, rp.center, "center")
        draw_text(s, RANK_SG[v["rank"]], self.f_med, WHITE, (cx + 260, rp.bottom + 10), "midtop")

        # jogada atual (virada) ou cartas reveladas
        items = None
        res = v["result"]
        if v["phase"] == "challenge" and last:
            items = [None] * last["n"]
        elif v["phase"] == "reveal" and res:
            items = [Card(*c) for c in res["cards"]]
        if not items:
            return

        step = 52
        total = CARD_W + step * (len(items) - 1)
        x0 = cx - total // 2
        for i, card in enumerate(items):
            x = x0 + i * step
            if card is None:
                s.blit(self.art.back, (x, top))
            else:
                ok = card.rank == res["rank"] or card.rank == JOKER_RANK
                pygame.draw.rect(s, GREEN_OK if ok else RED_BAD,
                                 (x - 4, top - 4, CARD_W + 8, CARD_H + 8), border_radius=12)
                s.blit(self.art.face(card), (x, top))

        if v["phase"] == "challenge":
            draw_text(s, f"{self.pname(last['player'])}: {claim_text(last['n'], last['rank'])}",
                      self.f_med, WHITE, (cx, top + CARD_H + 12), "midtop")
            if v["can_challenge"]:
                frac = max(0.0, 1.0 - (v["elapsed"] + self.view_t) / v["window"])
                bar = pygame.Rect(cx - 150, top + CARD_H + 58, 300, 10)
                pygame.draw.rect(s, (8, 44, 30), bar, border_radius=5)
                if frac > 0:
                    pygame.draw.rect(s, GOLD, pygame.Rect(bar.x, bar.y, int(bar.w * frac), bar.h),
                                     border_radius=5)
        else:
            text, color = ("VERDADE!", GREEN_OK) if res["truthful"] else ("MENTIRA!", RED_BAD)
            draw_text(s, text, self.f_big, color, (cx, top + CARD_H + 8), "midtop", shadow=True)

    def draw_log(self, s, v):
        x, y = 40, 196
        draw_text(s, "Registro", self.f_small, GOLD, (x, y - 4))
        lines = v["log"][-7:]
        for i, line in enumerate(lines):
            newest = i == len(lines) - 1
            font = self.fit_text(line, 290, [self.f_log, self.f_small])
            draw_text(s, line, font, WHITE if newest else DIM, (x, y + 26 + i * 24))

    def draw_status(self, s, v):
        phase = v["phase"]
        text = ""
        if phase in ("turn", "think"):
            if self.my_turn(v):
                text = f"Sua vez! Escolha de 1 a 4 cartas e diga que são {RANK_PL[v['rank']]}."
            else:
                text = f"Vez de {self.pname(v['current'])}..."
        elif phase == "challenge":
            last = v["last"]
            who = self.pname(last["player"])
            empty = v["players"][last["player"]]["count"] == 0
            if last["player"] == v["you"]:
                text = ("Você jogou sua última carta! Esperando alguém duvidar..." if empty
                        else "Esperando alguém duvidar...")
            elif v["can_challenge"]:
                if empty:
                    text = f"{who} ficou sem cartas! Se ninguém duvidar, vence."
                else:
                    text = f"{who} jogou {claim_text(last['n'], last['rank'])}. Você duvida?"
            else:
                text = "Você deixou passar..."
        elif phase == "reveal":
            text = v["log"][-1] if v["log"] else ""
        if text:
            font = self.fit_text(text, W - 120, [self.f_med, self.f_txt])
            draw_text(s, text, font, WHITE, (W // 2, 440), "midtop", shadow=True)

    def draw_hand(self, s, v):
        mouse = self.mouse_pos()
        rects = self.hand_layout()
        my_turn = self.my_turn(v)
        hover = self.hit_test(mouse) if my_turn else None
        s.set_clip(pygame.Rect(24, H - CARD_H - 28 - 40, W - 48, CARD_H + 28 + 40))
        for i, (card, rect) in enumerate(zip(self.hand, rects)):
            r = rect
            if i == hover and card not in self.selected:
                r = rect.move(0, -10)
            if card in self.selected:
                pygame.draw.rect(s, GOLD, r.inflate(8, 8), border_radius=12)
            s.blit(self.art.face(card), r.topleft)
        s.set_clip(None)

        active = v["current"] == v["you"] and v["phase"] != "over"
        me = v["players"][v["you"]]["name"]
        label = "Você" if self.mode == "solo" else f"Você ({me})"
        font = self.fit_text(label, 300, [self.f_med, self.f_txt, self.f_small])
        draw_text(s, label, font, GOLD if active else WHITE, (44, 496))
        draw_text(s, cartas(len(self.hand)), self.f_txt, DIM, (44, 530))
        _, total, max_scroll = self.hand_metrics()
        if max_scroll > 0:
            draw_text(s, "Arraste a mão para os lados", self.f_small, GOLD, (44, 560))
            track = pygame.Rect(60, H - 26, W - 120, 5)
            pygame.draw.rect(s, (8, 44, 30), track, border_radius=3)
            thumb_w = max(40, int(track.w * (W - 120) / total))
            thumb_x = track.x + int((track.w - thumb_w) * (self.hand_scroll / max_scroll))
            pygame.draw.rect(s, GOLD, (thumb_x, track.y, thumb_w, track.h), border_radius=3)
        else:
            draw_text(s, "ESC: limpar seleção  |  M: sair", self.f_small, (120, 170, 145), (44, 560))

    def draw_game_buttons(self, s, v):
        mouse = self.mouse_pos()
        phase = v["phase"]
        if phase != "over":
            draw_button(s, self.btn_exit, "Sair", self.f_small, (110, 60, 60), True, mouse)
        if self.my_turn(v):
            n = len(self.selected)
            draw_button(s, self.btn_play, f"JOGAR ({n})", self.f_med,
                        (40, 150, 80), 1 <= n <= 4, mouse)
            if n:
                draw_button(s, self.btn_clear, "Limpar", self.f_txt, (35, 100, 120), True, mouse)
        elif phase == "challenge" and v["can_challenge"]:
            draw_button(s, self.btn_call, "DUVIDO!  (D)", self.f_med,
                        (190, 45, 50), True, mouse)
            draw_button(s, self.btn_pass, "Deixar passar", self.f_txt, (40, 100, 120), True, mouse)
        elif phase == "reveal" and not self.skipped:
            msg = "Clique para continuar"
            draw_text(s, msg, self.f_small, DIM, (W - 60, 520), "topright")

    def draw_game_over(self, s, v):
        mouse = self.mouse_pos()
        s.blit(self.overlay, (0, 0))
        w = v["winner"]
        if w == v["you"]:
            draw_text(s, "VOCÊ VENCEU!", self.f_title, GOLD, (W // 2, 200), "midtop", shadow=True)
            sub = "Mandou bem no blefe!"
        else:
            name = self.pname(w)
            font = self.f_title if len(name) <= 10 else self.f_big
            draw_text(s, f"{name} venceu!", font, WHITE, (W // 2, 200), "midtop", shadow=True)
            sub = f"Você terminou com {cartas(len(self.hand))} na mão."
        draw_text(s, sub, self.f_med, DIM, (W // 2, 330), "midtop")
        if self.mode == "solo":
            draw_button(s, self.btn_over_a, "Jogar de novo", self.f_med, (40, 150, 80), True, mouse)
            draw_button(s, self.btn_over_b, "Menu", self.f_txt, (110, 60, 60), True, mouse)
        elif self.mode == "host":
            draw_button(s, self.btn_over_a, "Nova partida (voltar à sala)", self.f_txt,
                        (40, 150, 80), True, mouse)
            draw_button(s, self.btn_over_b, "Fechar a sala", self.f_txt, (110, 60, 60), True, mouse)
        else:
            draw_text(s, "Aguardando o anfitrião...", self.f_med, GOLD, (W // 2, 420), "midtop")
            draw_button(s, self.btn_over_b, "Sair", self.f_txt, (110, 60, 60), True, mouse)

    def draw_confirm(self, s):
        mouse = self.mouse_pos()
        s.blit(self.overlay, (0, 0))
        panel = pygame.Rect(W // 2 - 270, 250, 540, 230)
        pygame.draw.rect(s, (10, 56, 38), panel, border_radius=20)
        pygame.draw.rect(s, GOLD, panel, width=3, border_radius=20)
        if self.mode == "host":
            lines = ["Fechar a sala?", "Todos os jogadores serão desconectados."]
        elif self.mode == "client":
            lines = ["Sair da partida?", "Um bot vai assumir as suas cartas."]
        else:
            lines = ["Abandonar a partida?", ""]
        if self.screen_id == SC_LOBBY:
            lines[1] = ""
        draw_text(s, lines[0], self.f_big, WHITE, (W // 2, 278), "midtop")
        draw_text(s, lines[1], self.f_small, DIM, (W // 2, 340), "midtop")
        draw_button(s, self.btn_yes, "Sair (S)", self.f_txt,
                    (150, 50, 50), True, mouse)
        draw_button(s, self.btn_no, "Continuar (N)", self.f_txt,
                    (40, 110, 80), True, mouse)
