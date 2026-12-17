"""Posição das cartas da mão e rolagem por arrasto."""

import pygame

from .constantes import CARD_H, CARD_W, H, W


class MaoMixin:
    """Posição das cartas da mão e rolagem por arrasto."""

    def hand_metrics(self):
        """(passo entre cartas, largura total, rolagem máxima). Com muitas cartas a mão
        passa da tela e se rola arrastando ou com a roda do mouse."""
        n = len(self.hand)
        avail = W - 120
        if n <= 1:
            step = CARD_W + 10
        else:
            step = max(34, min(CARD_W + 10, (avail - CARD_W) / (n - 1)))
        total = CARD_W + step * max(0, n - 1)
        return step, total, max(0.0, total - avail)

    def in_hand_zone(self, pos):
        return pos[1] >= H - CARD_H - 28 - 34 and 24 <= pos[0] <= W - 24

    def hand_layout(self):
        n = len(self.hand)
        if n == 0:
            return []
        step, total, max_scroll = self.hand_metrics()
        self.hand_scroll = min(max(self.hand_scroll, 0.0), max_scroll)
        x0 = (W - total) / 2 if max_scroll == 0 else 60 - self.hand_scroll
        base_y = H - CARD_H - 28
        return [pygame.Rect(int(x0 + i * step),
                            base_y - (26 if c in self.selected else 0),
                            CARD_W, CARD_H)
                for i, c in enumerate(self.hand)]

    def hit_test(self, pos):
        if not 24 <= pos[0] <= W - 24:
            return None
        rects = self.hand_layout()
        for i in range(len(rects) - 1, -1, -1):     # a carta de cima é a da direita
            if rects[i].collidepoint(pos):
                return i
        return None
