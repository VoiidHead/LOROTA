"""Janela redimensionável, escala proporcional, tela cheia e tradução do mouse para a tela lógica."""

import pygame
import time

from .constantes import FELT, H, W
from .entrada import Ev


class JanelaMixin:
    """Janela redimensionável, escala proporcional, tela cheia e tradução do mouse para a tela lógica."""

    def open_window(self, fullscreen=False):
        """Abre a janela (redimensionável) ou a tela cheia."""
        if fullscreen:
            size, flags = (0, 0), pygame.FULLSCREEN
        else:
            size, flags = (W, H), pygame.RESIZABLE
            try:
                info = pygame.display.Info()
                if info.current_w > 0 and info.current_h > 0:
                    k = min(1.0, info.current_w * 0.92 / W, info.current_h * 0.86 / H)
                    size = (int(W * k), int(H * k))
            except pygame.error:
                pass
        try:
            return pygame.display.set_mode(size, flags)
        except pygame.error:
            return pygame.display.set_mode((W, H))

    def toggle_fullscreen(self):
        self.fullscreen = not self.fullscreen
        self.window = self.open_window(self.fullscreen)

    def to_logical(self, pos):
        """Posição na janela -> posição no jogo (1280x720)."""
        r, k = self.view_rect, self.view_scale
        return (int((pos[0] - r.x) / k), int((pos[1] - r.y) / k))

    def mouse_pos(self):
        """Posição do mouse no jogo (para o destaque dos botões)."""
        return self.to_logical(pygame.mouse.get_pos())

    def translate(self, e):
        """Traduz um evento do pygame em evento do jogo (ou None para ignorar)."""
        t = e.type
        if t == pygame.QUIT:
            return Ev(t)
        if t == pygame.KEYDOWN:
            key = e.key
            if key == pygame.K_F11 or (key == pygame.K_RETURN and getattr(e, "mod", 0) & pygame.KMOD_ALT):
                self.toggle_fullscreen()
                return None
            return Ev(t, key=key, unicode=getattr(e, "unicode", ""))
        if t in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEBUTTONUP):
            if e.button != 1:
                return None
            return Ev(t, button=1, pos=self.to_logical(e.pos))
        if t == pygame.MOUSEMOTION:
            return Ev(t, pos=self.to_logical(e.pos))
        if t == getattr(pygame, "MOUSEWHEEL", -4):
            return Ev(t, x=getattr(e, "x", 0), y=getattr(e, "y", 0))
        return None

    def present(self):
        """Mostra o quadro 1280x720 na janela, ajustado e centralizado (com barras)."""
        win = pygame.display.get_surface()
        if win is None:
            return
        self.window = win
        ww, wh = win.get_size()
        if ww < 2 or wh < 2:
            return
        k = min(ww / float(W), wh / float(H))
        dw, dh = max(1, int(W * k)), max(1, int(H * k))
        self.view_rect = pygame.Rect((ww - dw) // 2, (wh - dh) // 2, dw, dh)
        self.view_scale = k
        if self.view_rect.x or self.view_rect.y:
            win.fill(FELT)
        if (dw, dh) == (W, H):
            win.blit(self.canvas, self.view_rect.topleft)
            return
        t0 = time.perf_counter()
        try:
            sub = win.subsurface(self.view_rect)
            if self.fast_scale:
                pygame.transform.scale(self.canvas, (dw, dh), sub)
            else:
                pygame.transform.smoothscale(self.canvas, (dw, dh), sub)
        except (ValueError, TypeError, pygame.error):    # formato de tela que não aceita destino
            win.blit(pygame.transform.scale(self.canvas, (dw, dh)), self.view_rect.topleft)
        ms = (time.perf_counter() - t0) * 1000.0
        self._scale_ms = ms if not self._scale_ms else 0.9 * self._scale_ms + 0.1 * ms
        if self._scale_ms > 28.0:                        # aparelho lento: troca para o ajuste rápido
            self.fast_scale = True
