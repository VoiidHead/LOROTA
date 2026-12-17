"""Peças de desenho reutilizáveis: fontes, texto, botões e sliders."""

import os

import pygame

from .config import script_dir
from .constantes import GOLD, WHITE


def make_font(size, bold=False):
    try:
        return pygame.font.SysFont("segoeui,arial,dejavusans,liberationsans,helvetica,roboto",
                                   size, bold=bold)
    except (pygame.error, OSError, ValueError, TypeError):
        return pygame.font.Font(None, int(size * 1.15))


def draw_text(surf, text, font, color, pos, anchor="topleft", shadow=False):
    img = font.render(text, True, color)
    rect = img.get_rect(**{anchor: pos})
    if shadow:
        surf.blit(font.render(text, True, (0, 0, 0)), rect.move(2, 3))
    surf.blit(img, rect)
    return rect


BUTTON_MARGIN = 14
BUTTON_SHADOW = 4

_skin = {"src": None, "cache": {}}


def load_button_skin():
    """Carrega o fundo dos botões: imagens/layout/botao.png, numa pasta AO LADO do __main__.py.
    O jogo depende da imagem (não desenha o botão por código): para mudar o visual, troque o PNG.
    Ela deve ser cinza/branca, pois recebe a cor de cada botão; os últimos 4 pixels de altura são a sombra."""
    path = os.path.join(script_dir(), "imagens", "layout", "botao.png")
    try:
        img = pygame.image.load(path)
    except (pygame.error, OSError) as exc:
        raise RuntimeError(
            "Não foi possível carregar a imagem dos botões.\n"
            "O arquivo imagens/layout/botao.png precisa ficar ao lado do __main__.py.\n"
            "Procurado em: %s\nMotivo: %s" % (path, exc))
    try:
        img = img.convert_alpha()
    except pygame.error:
        pass
    _skin["src"] = img
    _skin["cache"] = {}


def _stretch_button(src, w, h):
    """Estica a imagem para w x h em 9 partes: os cantos e a sombra mantêm o tamanho, o meio estica."""
    m, mb = BUTTON_MARGIN, BUTTON_MARGIN + BUTTON_SHADOW
    sw, sh = src.get_size()
    if w < 2 * m or h < m + mb:
        return pygame.transform.smoothscale(src, (w, h))
    out = pygame.Surface((w, h), pygame.SRCALPHA)
    cols = ((0, m, 0, m), (m, sw - 2 * m, m, w - 2 * m), (sw - m, m, w - m, m))
    rows = ((0, m, 0, m), (m, sh - m - mb, m, h - m - mb), (sh - mb, mb, h - mb, mb))
    for sx, src_w, dx, dst_w in cols:
        for sy, src_h, dy, dst_h in rows:
            part = src.subsurface((sx, sy, src_w, src_h))
            if (src_w, src_h) != (dst_w, dst_h):
                part = pygame.transform.smoothscale(part, (dst_w, dst_h))
            out.blit(part, (dx, dy))
    return out


def button_image(w, h, color):
    """Fundo do botão w x h (mais a sombra) na cor dada, a partir da imagem; fica em cache."""
    cache = _skin["cache"]
    img = cache.get((w, h, color))
    if img is None:
        if _skin["src"] is None:
            load_button_skin()
        base = cache.get((w, h))
        if base is None:
            base = cache[(w, h)] = _stretch_button(_skin["src"], w, h + BUTTON_SHADOW)
        img = base.copy()
        img.fill(tuple(color) + (255,), special_flags=pygame.BLEND_RGBA_MULT)
        cache[(w, h, color)] = img
    return img


def draw_button(surf, rect, text, font, color, enabled=True, mouse=None):
    hover = enabled and mouse is not None and rect.collidepoint(mouse)
    col = color if enabled else (88, 100, 94)
    if hover:
        col = tuple(min(255, int(c * 1.15) + 12) for c in col)
    surf.blit(button_image(rect.w, rect.h, tuple(col)), rect.topleft)
    img = font.render(text, True, WHITE if enabled else (165, 172, 168))
    surf.blit(img, img.get_rect(center=rect.center))


def wrap_text(font, text, width):
    """Quebra um texto em linhas que cabem em `width` pixels (palavras longas são cortadas)."""
    lines, cur = [], ""
    for word in text.split(" "):
        trial = word if not cur else cur + " " + word
        if font.size(trial)[0] <= width:
            cur = trial
            continue
        if cur:
            lines.append(cur)
            cur = ""
        while font.size(word)[0] > width and len(word) > 1:
            k = len(word)
            while k > 1 and font.size(word[:k])[0] > width:
                k -= 1
            lines.append(word[:k])
            word = word[k:]
        cur = word
    if cur:
        lines.append(cur)
    return lines or [""]


def slider_value(rect, x, lo, hi):
    """Valor inteiro do slider para uma posição x (já em coordenadas do jogo)."""
    x0, x1 = rect.x + 18, rect.right - 18
    k = (x - x0) / float(max(1, x1 - x0))
    return max(lo, min(hi, lo + int(round(k * (hi - lo)))))


def draw_slider(surf, rect, value, lo, hi, enabled=True):
    x0, x1, cy = rect.x + 18, rect.right - 18, rect.centery
    k = (value - lo) / float(max(1, hi - lo))
    hx = int(x0 + (x1 - x0) * k)
    pygame.draw.rect(surf, (8, 44, 30), (x0 - 6, cy - 6, x1 - x0 + 12, 12), border_radius=6)
    pygame.draw.rect(surf, GOLD if enabled else (120, 150, 135),
                     (x0 - 6, cy - 6, hx - x0 + 6, 12), border_radius=6)
    for v in range(lo, hi + 1):
        tx = int(x0 + (x1 - x0) * (v - lo) / float(max(1, hi - lo)))
        pygame.draw.rect(surf, (70, 140, 105) if v > value else (150, 120, 30),
                         (tx - 1, cy + 12, 3, 8))
    pygame.draw.circle(surf, (8, 44, 30), (hx, cy), 19)
    pygame.draw.circle(surf, WHITE if enabled else (170, 180, 175), (hx, cy), 16)
    pygame.draw.circle(surf, GOLD if enabled else (120, 150, 135), (hx, cy), 10)
