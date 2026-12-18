"""Validação de tudo que chega pela rede, para um servidor ou cliente mal-intencionado não travar o jogo."""

from .constantes import (
    CHAT_MAX, JOKER_RANK, MAX_CARDS, MAX_DECKS, MAX_PLAYERS, MIN_CARDS,
    NAME_WIRE_MAX, ROOM_MAX, SKILLS, TOTAL_MAX,
    valid_card_values)


def _is_int(v, lo, hi):
    return isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi


def _valid_card(c):
    return (isinstance(c, (list, tuple)) and len(c) == 3 and _is_int(c[0], 0, JOKER_RANK)
            and _is_int(c[1], 0, 5) and valid_card_values(c[0], c[1])
            and _is_int(c[2], 0, MAX_DECKS - 1))


def valid_chat(m):
    try:
        return (isinstance(m["name"], str) and len(m["name"]) <= NAME_WIRE_MAX
                and isinstance(m["text"], str) and 1 <= len(m["text"]) <= CHAT_MAX
                and _is_int(m["idx"], 0, MAX_PLAYERS - 1))
    except (KeyError, TypeError):
        return False


def valid_state(m):
    try:
        n = len(m["players"])
        if not (m["phase"] in ("turn", "think", "challenge", "reveal", "over")
                and 2 <= n <= MAX_PLAYERS):
            return False
        for p in m["players"]:
            if not (isinstance(p["name"], str) and len(p["name"]) <= NAME_WIRE_MAX
                    and _is_int(p["count"], 0, TOTAL_MAX)
                    and isinstance(p.get("out", False), bool)):
                return False
        if not (_is_int(m["you"], 0, n - 1) and _is_int(m["current"], 0, n - 1)
                and _is_int(m["rank"], 0, 12) and _is_int(m["pile"], 0, TOTAL_MAX)):
            return False
        if not (isinstance(m["hand"], list) and len(m["hand"]) <= TOTAL_MAX
                and all(_valid_card(c) for c in m["hand"])):
            return False
        if not (isinstance(m["log"], list) and len(m["log"]) <= 30
                and all(isinstance(x, str) for x in m["log"])):
            return False
        last = m["last"]
        if last is not None and not (_is_int(last["player"], 0, n - 1)
                                     and _is_int(last["n"], 1, 4)
                                     and _is_int(last["rank"], 0, 12)):
            return False
        res = m["result"]
        if res is not None:
            if not (isinstance(res["cards"], list) and 1 <= len(res["cards"]) <= 4
                    and all(_valid_card(c) for c in res["cards"])
                    and _is_int(res["rank"], 0, 12) and isinstance(res["truthful"], bool)
                    and _is_int(res["player"], 0, n - 1) and _is_int(res["challenger"], 0, n - 1)
                    and _is_int(res["loser"], 0, n - 1) and _is_int(res["taken"], 0, TOTAL_MAX)):
                return False
        if m["winner"] is not None and not _is_int(m["winner"], 0, n - 1):
            return False
        return (isinstance(m["can_challenge"], bool) and isinstance(m["passed"], bool)
                and isinstance(m["elapsed"], (int, float))
                and isinstance(m["window"], (int, float)) and m["window"] > 0
                and isinstance(m["host"], bool))
    except (KeyError, TypeError):
        return False


def valid_lobby(m):
    try:
        players = m["players"]
        return (isinstance(players, list) and 1 <= len(players) <= MAX_PLAYERS
                and all(isinstance(p["name"], str) and len(p["name"]) <= NAME_WIRE_MAX
                        and p["kind"] in ("host", "human", "bot") for p in players)
                and _is_int(m["you"], 0, len(players) - 1)
                and _is_int(m["skill"], 0, len(SKILLS) - 1)
                and _is_int(m["target"], 2, MAX_PLAYERS) and _is_int(m["cards"], MIN_CARDS, MAX_CARDS)
                and isinstance(m["replace"], bool)
                and isinstance(m["room"], str) and len(m["room"]) <= ROOM_MAX
                and isinstance(m["ips"], list) and all(isinstance(x, str) for x in m["ips"])
                and (m["port"] is None or _is_int(m["port"], 1, 65535)))
    except (KeyError, TypeError):
        return False
