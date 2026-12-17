"""Imagens das cartas (pasta imagens: naipes, figuras e curingas, layout) e desenho das cartas."""

import os
import pygame

from .constantes import (
    CARD_H, CARD_RED, CARD_W, CLUBS,
    DIAMONDS, HEARTS, INK, JOKER_RANK,
    JOKER_SUITS, RANK_NAMES, SPADES)
from .widgets import make_font
from .config import script_dir


SUIT_FILES = {HEARTS: "copas", DIAMONDS: "ouros", SPADES: "espadas", CLUBS: "paus",
              JOKER_SUITS[0]: "curinga_vermelho", JOKER_SUITS[1]: "curinga_preto"}


def load_suit_images():
    """Carrega as imagens dos naipes (imagens/naipes: copas, ouros, espadas e paus) e dos curingas
    (imagens/figuras: curinga_vermelho e curinga_preto), na pasta "imagens" AO LADO do __main__.py.
    O jogo depende delas (não desenha naipes por código), então para mudar o visual basta trocar os PNGs."""
    base = os.path.join(script_dir(), "imagens")
    images = {}
    for suit, name in SUIT_FILES.items():
        done = [x for x, n in SUIT_FILES.items() if n == name and x in images]
        if done:
            images[suit] = images[done[0]]
            continue
        folder = os.path.join(base, "figuras" if suit in JOKER_SUITS else "naipes")
        path = os.path.join(folder, name + ".png")
        try:
            img = pygame.image.load(path)
        except (pygame.error, OSError) as exc:
            raise RuntimeError(
                "Não foi possível carregar a imagem '%s'.\n"
                "A pasta \"imagens\" precisa ficar ao lado do __main__.py, com: naipes (copas, ouros, espadas, paus) "
                "e figuras (curinga_vermelho e curinga_preto), todos .png.\nProcurado em: %s\nMotivo: %s" % (name, path, exc))
        try:
            images[suit] = img.convert_alpha()
        except pygame.error:
            images[suit] = img
    return images


# ----------------------------------------------------------------------------
# Figuras do Valete, da Dama e do Rei (desenhadas por código)
# ----------------------------------------------------------------------------

COURT_W, COURT_H = 24, 76          # tamanho da moldura da figura na carta
COURT_POS = (24, 14)               # onde ela fica dentro da carta de 72 x 104
COURT_NAMES = {10: "valete", 11: "dama", 12: "rei"}


def load_court_images():
    """Carrega as figuras do Valete, da Dama e do Rei de imagens/figuras, AO LADO do __main__.py:
    valete_copas.png, dama_ouros.png, rei_paus.png etc. (3 figuras x 4 naipes = 12 PNGs).
    O tamanho do arquivo pode ser qualquer um: o jogo ajusta para a moldura. Para mudar o visual, troque os PNGs."""
    folder = os.path.join(script_dir(), "imagens", "figuras")
    images = {}
    for rank, rname in COURT_NAMES.items():
        for suit, sname in SUIT_FILES.items():
            if suit in JOKER_SUITS:
                continue
            path = os.path.join(folder, "%s_%s.png" % (rname, sname))
            try:
                img = pygame.image.load(path)
            except (pygame.error, OSError) as exc:
                raise RuntimeError(
                    "Não foi possível carregar a figura '%s_%s'.\n"
                    "A pasta \"imagens/figuras\" (com valete_, dama_ e rei_ + copas, ouros, espadas e paus, todos .png) precisa ficar "
                    "ao lado do __main__.py.\nProcurado em: %s\nMotivo: %s" % (rname, sname, path, exc))
            try:
                img = img.convert_alpha()
            except pygame.error:
                pass
            if img.get_size() != (COURT_W, COURT_H):
                img = pygame.transform.smoothscale(img, (COURT_W, COURT_H))
            images[(rank, suit)] = img
    return images


def load_card_layout():
    """Carrega o layout da carta (fundo branco com borda): imagens/layout/carta.png, 72 x 104, numa pasta AO LADO
    do __main__.py. Para mudar o formato da carta (cantos, cor, borda), basta trocar o PNG."""
    path = os.path.join(script_dir(), "imagens", "layout", "carta.png")
    try:
        img = pygame.image.load(path)
    except (pygame.error, OSError) as exc:
        raise RuntimeError(
            "Não foi possível carregar o layout da carta.\n"
            "O arquivo imagens/layout/carta.png precisa ficar ao lado do __main__.py.\n"
            "Procurado em: %s\nMotivo: %s" % (path, exc))
    try:
        img = img.convert_alpha()
    except pygame.error:
        pass
    if img.get_size() != (CARD_W, CARD_H):
        img = pygame.transform.smoothscale(img, (CARD_W, CARD_H))
    return img


class CardArt:
    """Gera (e guarda em cache) as imagens das cartas. Os naipes vêm de PNGs."""

    def __init__(self):
        self.f_rank = make_font(20, True)
        self.f_side = make_font(13, True)
        self._faces = {}
        self._suit_src = load_suit_images()
        self._layout = load_card_layout()
        self._court = load_court_images()
        self._suit_cache = {}
        self.back = self._make_back()
        self.small_back = pygame.transform.smoothscale(self.back, (34, 49))

    def suit_image(self, suit, size):
        """Naipe ajustado a um quadrado size x size."""
        src = self._suit_src[suit]
        img = self._suit_cache.get((suit, size))
        if img is None:
            w, h = src.get_size()
            k = size / float(max(w, h, 1))
            img = pygame.transform.smoothscale(src, (max(1, int(round(w * k))),
                                                     max(1, int(round(h * k)))))
            self._suit_cache[(suit, size)] = img
        return img

    def _blit_suit(self, surf, suit, cx, cy, size):
        img = self.suit_image(suit, size)
        surf.blit(img, img.get_rect(center=(cx, cy)))

    def face(self, card):
        key = (card.rank, card.suit)                     # o baralho de origem não muda o desenho
        img = self._faces.get(key)
        if img is None:
            img = self._faces[key] = self._make_face(card)
        return img

    def _make_face(self, card):
        w, h = CARD_W, CARD_H
        surf = self._layout.copy()                       # fundo e borda vêm de layout/carta.png
        if card.rank == JOKER_RANK:                      # curinga: chapéu de bobo da corte no centro e "JOKER" nas laterais
            self._blit_suit(surf, card.suit, w // 2, h // 2, 48)
            color = CARD_RED if card.suit == JOKER_SUITS[0] else INK
            side = pygame.transform.rotate(self.f_side.render("JOKER", True, color), 90)
            sw, sh = side.get_size()
            surf.blit(side, (4, 6))
            surf.blit(pygame.transform.rotate(side, 180), (w - 4 - sw, h - 6 - sh))
            return surf
        color = CARD_RED if card.suit in (HEARTS, DIAMONDS) else INK
        court = card.rank >= 10                          # Valete, Dama e Rei têm figura no lugar do naipe grande
        if court:
            surf.blit(self._court[(card.rank, card.suit)], COURT_POS)

        # Canto (valor + naipe pequeno) e naipe central ocupam áreas separadas: o central fica
        # entre o canto de cima (termina em y~37) e o de baixo (começa em y~67), sem encostar.
        corner = pygame.Surface((36, 36), pygame.SRCALPHA)
        txt = self.f_rank.render(RANK_NAMES[card.rank], True, color)
        corner.blit(txt, (txt.get_rect(midtop=(18, -3))))
        self._blit_suit(corner, card.suit, 18, 27, 13)
        dx = -1 if court else 3                          # nas figuras o canto vai um pouco p/ a esquerda, fora da moldura
        surf.blit(corner, (dx, 3))
        surf.blit(pygame.transform.rotate(corner, 180), (w - 36 - dx, h - 36 - 3))

        if not court:
            self._blit_suit(surf, card.suit, w // 2, h // 2, 28)
        return surf

    def _make_back(self):
        w, h = CARD_W, CARD_H
        surf = pygame.Surface((w, h), pygame.SRCALPHA)
        pygame.draw.rect(surf, (250, 250, 245), (0, 0, w, h), border_radius=9)
        inner = pygame.Rect(5, 5, w - 10, h - 10)
        pygame.draw.rect(surf, (36, 70, 160), inner, border_radius=6)
        for x in range(inner.left + 8, inner.right - 4, 10):
            for y in range(inner.top + 8, inner.bottom - 4, 10):
                pygame.draw.circle(surf, (120, 150, 230), (x, y), 2)
        pygame.draw.rect(surf, (200, 215, 255), inner, width=2, border_radius=6)
        pygame.draw.rect(surf, (70, 70, 75), (0, 0, w, h), width=2, border_radius=9)
        return surf
