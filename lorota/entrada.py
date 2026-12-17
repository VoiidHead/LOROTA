"""Eventos de entrada normalizados e limites dos campos de texto."""

from .constantes import CHAT_MAX, MAX_NAME


FIELD_LIMITS = {"name": MAX_NAME, "host": 40, "port": 5, "chat": CHAT_MAX}


def field_accepts(key, ch):
    if key == "port":
        return ch.isdigit()
    if key == "host":
        return ch.isalnum() or ch in ".-:_"
    return ch.isprintable()


class Ev:
    """Evento já traduzido para o jogo (posições em coordenadas lógicas 1280x720)."""

    def __init__(self, type, **kw):
        self.type = type
        self.__dict__.update(kw)
