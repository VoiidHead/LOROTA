"""Aplicativo principal: junta as telas, o laço do jogo e a função main()."""

import os
import pygame
import random

from .constantes import (
    DEFAULT_PORT, FELT, FPS, H,
    DEFAULT_CARDS, MAX_CARDS, MAX_PLAYERS, MIN_CARDS, SC_GAME, SC_HOST,
    SC_JOIN, SC_LOBBY, SC_MENU, SC_SOLO,
    W)
from .textos import clean_name
from .rede import RemoteClient
from .widgets import load_button_skin, make_font
from .config import load_config, save_config, script_dir
from .arte_cartas import CardArt
from .entrada import FIELD_LIMITS
from .sessao import SessaoMixin
from .chat import ChatMixin
from .janela import JanelaMixin
from .eventos import EventosMixin
from .mao import MaoMixin
from .tela_menus import TelaMenusMixin
from .tela_jogo import TelaJogoMixin


class App(SessaoMixin, ChatMixin, JanelaMixin, EventosMixin, MaoMixin, TelaMenusMixin, TelaJogoMixin):
    """Aplicativo do jogo."""

    def set_window_icon(self):
        """Ícone da janela (imagens/layout/icone.png); se faltar, o jogo abre sem ícone."""
        try:
            path = os.path.join(script_dir(), "imagens", "layout", "icone.png")
            pygame.display.set_icon(pygame.image.load(path))
        except (pygame.error, OSError):
            pass

    def __init__(self):
        pygame.init()
        pygame.display.set_caption("Lorota")
        self.set_window_icon()
        self.fullscreen = False
        self.window = self.open_window()
        self.canvas = pygame.Surface((W, H))
        self.screen = self.canvas         # o jogo desenha em 1280x720 e depois é ajustado à janela
        self.view_rect = pygame.Rect(0, 0, W, H)
        self.view_scale = 1.0
        self.fast_scale = False
        self._scale_ms = 0.0
        self.clock = pygame.time.Clock()
        self.rng = random.Random()
        self.running = True

        self.f_title = make_font(92, True)
        self.f_big = make_font(46, True)
        self.f_med = make_font(27, True)
        self.f_txt = make_font(22)
        self.f_small = make_font(18)
        self.f_log = make_font(17)
        self.f_rank_big = make_font(84, True)
        self.art = CardArt()
        load_button_skin()
        self.overlay = pygame.Surface((W, H), pygame.SRCALPHA)
        self.overlay.fill((0, 0, 0, 150))

        # configurações e campos de texto
        cfg = load_config()
        self.fields = {
            "name": clean_name(cfg.get("name"), "Jogador"),
            "host": str(cfg.get("host", ""))[:FIELD_LIMITS["host"]],
            "port": str(cfg.get("port", DEFAULT_PORT))[:FIELD_LIMITS["port"]],
            "chat": "",
        }
        self.focus = "name"
        self.notice = ""
        self.notice_err = True
        self.num_players = 4
        self.num_cards = DEFAULT_CARDS
        self.slider_drag = None
        self.slider_vals = {}
        self.skill_idx = 1

        # rede / partida
        self.mode = None            # None, "solo", "host" ou "client"
        self.server = None
        self.link = None
        self.lobby = None
        self.view = None
        self.view_t = 0.0
        self.hand = []
        self.selected = set()
        self.skipped = False
        self.found_rooms = []
        self.searching = False

        # chat
        self.chat = []
        self.chat_typing = False

        # mão
        self.hand_scroll = 0.0
        self.drag = None

        self.screen_id = SC_MENU
        self.confirm_exit = False
        self.build_layout()

    def build_layout(self):
        R = pygame.Rect
        cx = W // 2
        # menu principal
        self.menu_btns = {
            "solo": R(cx - 230, 250, 460, 70),
            "host": R(cx - 230, 335, 460, 70),
            "join": R(cx - 230, 420, 460, 70),
            "quit": R(cx - 100, 515, 200, 54),
        }
        # contra bots
        self.solo_sliders = {"players": (R(340, 176, 600, 48), 2, MAX_PLAYERS),
                             "cards": (R(340, 276, 600, 48), MIN_CARDS, MAX_CARDS)}
        self.menu_skill_btns = [(i, R(425 + i * 150, 386, 130, 52)) for i in range(3)]
        self.btn_start = R(cx - 140, 490, 280, 68)
        self.btn_back = R(60, H - 100, 170, 52)
        # criar sala
        self.host_fields = {"name": R(cx - 190, 250, 380, 52), "port": R(cx - 190, 350, 380, 52)}
        self.btn_create = R(cx - 150, 450, 300, 62)
        self.btn_back_center = R(cx - 150, 530, 300, 54)
        # entrar em sala
        self.join_fields = {"name": R(120, 190, 380, 52), "host": R(120, 280, 380, 52),
                            "port": R(120, 370, 380, 52)}
        self.btn_connect = R(120, 450, 380, 62)
        self.btn_join_back = R(120, 530, 380, 54)
        self.rooms_box = R(620, 170, 540, 320)
        self.room_rows = [R(632, 182 + i * 60, 516, 52) for i in range(5)]
        self.btn_search = R(620, 500, 540, 52)
        # saguão
        self.lobby_rows = [R(50 + (i // 6) * 440, 190 + (i % 6) * 58, 420, 52)
                           for i in range(MAX_PLAYERS)]
        self.lobby_sliders = {"players": (R(960, 212, 280, 48), 2, MAX_PLAYERS),
                              "cards": (R(960, 292, 280, 48), MIN_CARDS, MAX_CARDS)}
        self.lobby_skill_btns = [R(960, 368 + i * 44, 280, 38) for i in range(3)]
        self.btn_replace = R(960, 502, 280, 46)
        self.btn_lobby_start = R(960, 592, 280, 70)
        self.btn_lobby_leave = R(60, 620, 170, 52)
        # jogo
        self.btn_play = R(W - 250, 498, 210, 56)
        self.btn_call = R(W - 490, 498, 230, 56)
        self.btn_pass = R(W - 250, 498, 210, 56)
        self.btn_over_a = R(cx - 180, 470, 360, 60)
        self.btn_over_b = R(cx - 180, 545, 360, 54)
        self.btn_exit = R(24, 24, 104, 44)
        self.btn_clear = R(W - 490, 498, 230, 56)
        # confirmação de saída
        self.btn_yes = R(cx - 230, 380, 210, 56)
        self.btn_no = R(cx + 20, 380, 210, 56)

    @property
    def field_rects(self):
        return self.host_fields if self.screen_id == SC_HOST else self.join_fields

    def goto(self, sc):
        self.screen_id = sc
        self.confirm_exit = False
        self.notice = ""
        self.drag = None
        self.slider_drag = None
        self.hand_scroll = 0.0
        try:
            if sc in (SC_HOST, SC_JOIN):
                pygame.key.set_repeat(350, 40)
            else:
                pygame.key.set_repeat()
        except (pygame.error, TypeError):
            pass
        if sc == SC_HOST:
            self.focus = "name"
        elif sc == SC_JOIN:
            self.focus = "host" if self.fields["name"] else "name"
            self.search_rooms()

    def set_notice(self, text, err=True):
        self.notice = text
        self.notice_err = err

    def save_cfg(self):
        save_config({"name": clean_name(self.fields["name"]), "host": self.fields["host"],
                     "port": self.fields["port"]})

    def fit_text(self, text, max_w, fonts):
        for f in fonts:
            if f.size(text)[0] <= max_w:
                return f
        return fonts[-1]

    def pname(self, idx):
        v = self.view
        if idx == v["you"]:
            return "Você"
        p = v["players"][idx]
        if p.get("out"):
            return p["name"] + " (saiu)"
        return p["name"] + (" (bot)" if p.get("left") else "")

    def my_turn(self, v=None):
        v = v or self.view
        return v is not None and v["phase"] == "turn" and v["current"] == v["you"]

    def update(self, dt):
        self.view_t += dt
        if self.server is not None:
            self.server.update(dt)
        self.pump()
        if self.mode == "client" and isinstance(self.link, RemoteClient) \
                and self.screen_id == SC_JOIN:
            if self.link.status == "failed":
                self.set_notice(self.link.error or "Não foi possível conectar.")
                self.drop_link()
            elif self.link.status == "connected":
                self.set_notice("Conectado! Entrando na sala...", err=False)

    def draw(self):
        s = self.screen
        s.fill(FELT)                    # fundo liso: um verde só (as sobras da janela têm a mesma cor)
        sc = self.screen_id
        if sc == SC_MENU:
            self.draw_main_menu(s)
        elif sc == SC_SOLO:
            self.draw_solo(s)
        elif sc == SC_HOST:
            self.draw_host_setup(s)
        elif sc == SC_JOIN:
            self.draw_join(s)
        elif sc == SC_LOBBY:
            self.draw_lobby(s)
        elif sc == SC_GAME:
            self.draw_game(s)
        if sc in (SC_LOBBY, SC_GAME):
            self.draw_chat(s)
        if self.confirm_exit:
            self.draw_confirm(s)

    def run(self):
        while self.running:
            dt = min(self.clock.tick(FPS) / 1000.0, 0.1)
            for pe in pygame.event.get():
                e = self.translate(pe)
                if e is not None:
                    self.handle_event(e)
            self.update(dt)
            self.draw()
            self.present()
            pygame.display.flip()
        pygame.quit()


def main():
    App().run()
