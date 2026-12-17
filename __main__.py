#!/usr/bin/env python3
# -*- coding: utf-8 -*-
try:
    from lorota.app import main
except ImportError as ex:
    if getattr(ex, "name", None) == "pygame":
        print("Este jogo precisa do Pygame.  Instale com: pip install pygame-ce")
    raise

if __name__ == "__main__":
    main()
