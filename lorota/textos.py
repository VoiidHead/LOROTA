"""Pequenas funções de texto: nome das jogadas, plural de cartas e limpeza de nomes."""

from .constantes import MAX_NAME, RANK_PL, RANK_SG


def claim_text(n, rank):
    """Ex.: '1 Dama', '3 Reis'."""
    return f"{n} {RANK_SG[rank] if n == 1 else RANK_PL[rank]}"


def cartas(n):
    return f"{n} carta" + ("" if n == 1 else "s")


def clean_name(raw, default="Jogador", limit=MAX_NAME):
    """Nome seguro para exibir: só caracteres imprimíveis, até `limit`."""
    if not isinstance(raw, str):
        return default
    text = "".join(ch for ch in raw if ch.isprintable()).strip()
    return text[:limit] or default
