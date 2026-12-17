#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import collections
import json
import math
import os
import queue
import random
import socket
import threading
import time
from collections import namedtuple

try:
    import pygame
except ImportError:
    print("Este jogo precisa do Pygame. No Pydroid: menu Pip > pygame")
    raise


# ============================================================================
# Constantes
# ============================================================================


W, H = 1280, 720


MOBILE_FPS = 30                 # no celular 30 quadros bastam e poupam a bateria


CARD_W, CARD_H = 72, 104


RANK_NAMES = ["A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K"]


RANK_SG = ["Ás", "Dois", "Três", "Quatro", "Cinco", "Seis", "Sete",
           "Oito", "Nove", "Dez", "Valete", "Dama", "Rei"]


RANK_PL = ["Ases", "Dois", "Três", "Quatros", "Cincos", "Seis", "Setes",
           "Oitos", "Noves", "Dezes", "Valetes", "Damas", "Reis"]


HEARTS, DIAMONDS, SPADES, CLUBS = range(4)


JOKER_RANK = 13                 # os 2 curingas são Card(13, 4) e Card(13, 5)


JOKER_SUITS = (4, 5)


DECK_SIZE = 54                  # por baralho: 52 cartas + 2 curingas


def valid_card_values(rank, suit):
    """Carta comum (valor 0..12, naipe 0..3) ou curinga (valor 13, naipe 4 ou 5)."""
    return (0 <= rank <= 12 and 0 <= suit <= 3) or (rank == JOKER_RANK and suit in JOKER_SUITS)


FELT = (22, 98, 66)


GOLD = (240, 196, 60)


WHITE = (245, 245, 245)


DIM = (170, 205, 185)


INK = (28, 28, 34)


CARD_RED = (212, 0, 0)


GREEN_OK = (90, 220, 120)


RED_BAD = (235, 70, 70)


SKILLS = [("Fácil", 0.6), ("Normal", 1.0), ("Difícil", 1.35)]


# Rede
PROTOCOL = 3                    # sobe quando o protocolo muda de forma incompatível


DEFAULT_PORT = 5555             # porta TCP da sala


DISCOVERY_PORT = 5556           # porta UDP usada para achar salas na rede


DISCOVERY_PING = b"LOROTA?1"


MAX_PLAYERS = 12


MAX_DECKS = 6


CHAT_MAX = 100                  # tamanho máximo de uma mensagem do chat


CHAT_KEEP = 40                  # mensagens guardadas na tela


CHAT_COOLDOWN = 0.4             # segundos mínimos entre mensagens de um mesmo jogador


TOTAL_MAX = DECK_SIZE * MAX_DECKS      # maior número de cartas possível numa partida


DEFAULT_TARGET = 4              # jogadores de uma sala nova (anfitrião + bots)


MAX_NAME = 12                   # nome de jogador


ROOM_MAX = 24                   # nome da sala ("Sala de " + nome do anfitrião)


NAME_WIRE_MAX = 32              # maior nome aceito vindo da rede (o servidor honesto manda menos)


MAX_LINE = 65536                # maior mensagem aceita (bytes)


HEARTBEAT = 4.0                 # segundos entre mensagens "estou vivo"


NET_TIMEOUT = 15.0              # sem notícias por tanto tempo = conexão caiu


# Telas da interface
SC_MENU, SC_SOLO, SC_HOST, SC_JOIN, SC_LOBBY, SC_GAME = range(6)


# ============================================================================
# Textos
# ============================================================================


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


# ============================================================================
# Regras do jogo e bots
# ============================================================================


# "deck" identifica o baralho de origem, para que cartas iguais de baralhos diferentes
# continuem sendo cartas distintas.
Card = namedtuple("Card", "rank suit deck", defaults=(0,))


Play = namedtuple("Play", "player cards rank")


Result = namedtuple("Result", "challenger play truthful loser taken")


class Player:
    def __init__(self, name):
        self.name = name
        self.hand = []
        self.out = False          # eliminado (saiu da partida sem bot para assumir)

    def sort_hand(self):
        self.hand.sort(key=lambda c: (c.rank, c.suit, c.deck))


class Game:
    """Estado de uma partida. Cada jogador é identificado pelo seu índice."""

    def __init__(self, names=4, rng=None, decks=1):
        if isinstance(names, int):
            names = ["Você"] + [f"Bot {i}" for i in range(1, names)]
        self.rng = rng or random.Random()
        self.players = [Player(n) for n in names]
        count = len(self.players)

        self.decks = max(1, min(MAX_DECKS, int(decks)))
        deck = []
        for d in range(self.decks):
            deck += [Card(r, s, d) for r in range(13) for s in range(4)]
            deck += [Card(JOKER_RANK, s, d) for s in JOKER_SUITS]   # 2 curingas por baralho
        self.rng.shuffle(deck)
        for i, card in enumerate(deck):
            self.players[i % count].hand.append(card)
        for p in self.players:
            p.sort_hand()

        self.pile = []
        self.current = self.rng.randrange(count)
        self.rank = 0            # carta da vez (0 = Ás)
        self.last = None         # última jogada (Play) ainda sujeita a dúvida
        self.winner = None

    def play(self, cards):
        assert self.last is None, "já existe uma jogada pendente"
        assert 1 <= len(cards) <= 4, "jogue de 1 a 4 cartas"
        hand = self.players[self.current].hand
        for c in cards:
            hand.remove(c)
        self.pile.extend(cards)
        self.last = Play(self.current, tuple(cards), self.rank)

    def challenge(self, challenger):
        """Alguém gritou DUVIDO. Resolve e devolve o resultado."""
        play = self.last
        truthful = all(c.rank == play.rank or c.rank == JOKER_RANK for c in play.cards)   # curinga vale tudo
        loser = challenger if truthful else play.player
        taker = self.players[loser]
        taken = len(self.pile)
        if not taker.out:                               # quem já saiu da partida não recebe cartas
            taker.hand.extend(self.pile)
            taker.sort_hand()
        self.pile = []
        self.last = None
        self._check_winner()
        return Result(challenger, play, truthful, loser, taken)

    def accept(self):
        """Ninguém duvidou da última jogada."""
        self.last = None
        self._check_winner()

    def advance(self):
        n = len(self.players)
        for _ in range(n):                              # pula quem foi eliminado
            self.current = (self.current + 1) % n
            if not self.players[self.current].out:
                break
        self.rank = (self.rank + 1) % 13

    def active_players(self):
        return [i for i, p in enumerate(self.players) if not p.out]

    def eliminate(self, idx):
        """O jogador saiu e não há bot para assumir: as cartas dele vão para a pilha."""
        p = self.players[idx]
        if p.out:
            return
        p.out = True
        self.pile.extend(p.hand)
        p.hand = []
        alive = self.active_players()
        if len(alive) == 1 and self.winner is None:
            self.winner = alive[0]                       # sobrou um só: vence

    def _check_winner(self):
        for i, p in enumerate(self.players):
            if not p.out and not p.hand:
                self.winner = i
                return


def pick_bluff_cards(game, idx, pool, k, rng):
    """Escolhe k cartas para mentir: prefere as que o bot não vai poder
    jogar honestamente nas próximas rodadas e as que estão sozinhas na mão."""
    n = len(game.players)
    soon = {(game.rank + n * j) % 13 for j in range(1, 4)}
    counts = {}
    for c in game.players[idx].hand:
        counts[c.rank] = counts.get(c.rank, 0) + 1
    ranked = sorted(pool, key=lambda c: (c.rank in soon, counts[c.rank] > 1, rng.random()))
    return ranked[:k]


def bot_pick_cards(game, idx, rng):
    p = game.players[idx]
    good = [c for c in p.hand if c.rank == game.rank or c.rank == JOKER_RANK]   # curinga é sempre verdade
    others = [c for c in p.hand if c.rank != game.rank and c.rank != JOKER_RANK]
    if good:
        k = len(good) if rng.random() < 0.8 else rng.randint(1, len(good))
        k = min(k, 4)             # com curingas pode haver mais de 4 cartas "boas"
        chosen = rng.sample(good, k)
        if others and len(chosen) < 4 and rng.random() < 0.15:
            chosen += pick_bluff_cards(game, idx, others, 1, rng)
        return chosen
    # Sem a carta da vez: precisa blefar.
    k = 1 if rng.random() < 0.65 else 2
    if len(p.hand) <= 3 and rng.random() < 0.5:
        k = len(p.hand)
    k = max(1, min(k, len(others), 4))
    return pick_bluff_cards(game, idx, others, k, rng)


# Chance base de um bot duvidar, conforme quantas cartas foram jogadas.
CHALLENGE_BASE = {1: 0.02, 2: 0.04, 3: 0.09, 4: 0.18}


CHALLENGE_PILE_SCALE = 6.0


LAST_CARD_CHALLENGE = 0.45


def bot_wants_challenge(game, idx, rng, skill=1.0):
    play = game.last
    me = game.players[idx]
    liar = game.players[play.player]
    n = len(play.cards)
    mine = sum(1 for c in me.hand if c.rank == play.rank)
    mine_jokers = sum(1 for c in me.hand if c.rank == JOKER_RANK)

    # Verdade só é possível com cartas da vez + curingas que não estão na minha mão
    # (por baralho: 4 cartas da vez + 2 curingas).
    if n + mine + mine_jokers > 6 * game.decks:
        return rng.random() < min(1.0, 0.85 + 0.15 * skill)

    base = CHALLENGE_BASE[n]
    base += 0.05 * mine / game.decks
    left = len(liar.hand)
    if left == 0:
        base = max(base, LAST_CARD_CHALLENGE)
    else:
        if left <= 2:
            base += 0.08
        base *= 1.0 / (1.0 + len(game.pile) / CHALLENGE_PILE_SCALE)
    return rng.random() < max(0.0, min(0.95, base * skill))


# ============================================================================
# Rede (TCP, cliente e descoberta UDP)
# ============================================================================


def encode(msg):
    return (json.dumps(msg, separators=(",", ":"), ensure_ascii=False) + "\n").encode("utf-8")


def describe_net_error(ex):
    if isinstance(ex, ConnectionRefusedError):
        return "Conexão recusada. Confira o IP, a porta e se a sala está aberta."
    if isinstance(ex, (socket.timeout, TimeoutError)):
        return "Ninguém respondeu nesse endereço (tempo esgotado)."
    if isinstance(ex, socket.gaierror):
        return "Endereço inválido."
    return f"Falha na conexão: {ex}"


def _read_lines(sock, on_line):
    """Lê o socket (bloqueando) e chama on_line(bytes) para cada linha.
    Termina quando a conexão fecha, on_line devolve False ou chega lixo demais."""
    buf = b""
    while True:
        try:
            data = sock.recv(4096)
        except OSError:
            return
        if not data:
            return
        buf += data
        while True:
            i = buf.find(b"\n")
            if i < 0:
                break
            line, buf = buf[:i], buf[i + 1:]
            if len(line) > MAX_LINE:
                return
            if line.strip() and on_line(line) is False:
                return
        if len(buf) > MAX_LINE:
            return


class ServerConn:
    """Um cliente conectado por TCP, do ponto de vista do servidor."""

    FLOOD_MSGS = 80               # mais que isso em 1 segundo = enxurrada: derruba o cliente

    def __init__(self, sock, addr, inbox):
        self.sock = sock
        self.addr = addr
        self.inbox = inbox
        self.out = queue.Queue()
        self.alive = True
        self.last_rx = time.monotonic()
        self._bad = 0
        self._stamps = collections.deque(maxlen=self.FLOOD_MSGS)
        try:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass

    def start(self):
        """Só inicia as threads depois que o servidor já registrou esta conexão;
        senão o primeiro 'hello' poderia chegar antes do registro e se perder."""
        threading.Thread(target=self._reader, daemon=True).start()
        threading.Thread(target=self._writer, daemon=True).start()

    def send(self, msg):
        if self.alive:
            self.out.put(encode(msg))

    def close(self, graceful=False):
        """graceful=True envia o que estiver na fila antes de fechar."""
        if graceful:
            self.out.put(None)
        else:
            self._kill()

    def _kill(self):
        self.alive = False
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass
        self.out.put(None)

    def _on_line(self, line):
        now = time.monotonic()
        self.last_rx = now
        self._stamps.append(now)
        if len(self._stamps) == self._stamps.maxlen and now - self._stamps[0] < 1.0:
            return False
        try:
            msg = json.loads(line.decode("utf-8"))
        except (ValueError, RecursionError):
            msg = None
        if isinstance(msg, dict):
            self.inbox.put(("msg", self, msg))
            return True
        self._bad += 1
        return self._bad < 5

    def _reader(self):
        _read_lines(self.sock, self._on_line)
        self.inbox.put(("closed", self, None))
        self._kill()

    def _writer(self):
        while True:
            data = self.out.get()
            if data is None:
                break
            try:
                self.sock.sendall(data)
            except OSError:
                break
        self._kill()


class RemoteClient:
    """Conexão do jogador com a sala de outra pessoa (lado do cliente).
    A conexão é feita em segundo plano; olhe .status: connecting/connected/failed/closed."""

    def __init__(self, host, port, name):
        self.status = "connecting"
        self.error = ""
        self.name = name
        self.sock = None
        self.incoming = queue.Queue()
        self.out = queue.Queue()
        self.last_rx = time.monotonic()
        self._last_hb = time.monotonic()
        self._user_closed = False
        self._final = False         # o servidor já explicou por que a conexão acabou
        threading.Thread(target=self._run, args=(host, port), daemon=True).start()

    def _run(self, host, port):
        try:
            sock = socket.create_connection((host, port), timeout=4.0)
        except (OSError, ValueError, OverflowError) as ex:
            self.error = describe_net_error(ex)
            self.status = "failed"
            return
        sock.settimeout(None)
        try:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        self.sock = sock
        self.last_rx = time.monotonic()
        self.status = "connected"
        threading.Thread(target=self._writer, daemon=True).start()
        self.tx({"t": "hello", "name": self.name, "v": PROTOCOL})
        _read_lines(sock, self._on_line)
        if not self._user_closed and self.status != "closed":
            self.status = "closed"
            if not self._final:
                self.incoming.put({"t": "closed", "reason": "A conexão com o anfitrião caiu."})
        self._kill()

    def _on_line(self, line):
        self.last_rx = time.monotonic()
        try:
            msg = json.loads(line.decode("utf-8"))
        except (ValueError, RecursionError):
            return True
        if isinstance(msg, dict):
            if msg.get("t") in ("closed", "reject"):
                self._final = True
            self.incoming.put(msg)
        return True

    def _writer(self):
        while True:
            data = self.out.get()
            if data is None:
                break
            try:
                self.sock.sendall(data)
            except OSError:
                break
        self._kill()

    def _kill(self):
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except (OSError, AttributeError):
            pass
        try:
            self.sock.close()
        except (OSError, AttributeError):
            pass
        self.out.put(None)

    def tx(self, msg):
        """Envia uma mensagem ao servidor."""
        if self.status in ("connecting", "connected"):
            self.out.put(encode(msg))

    def poll(self):
        """Devolve as mensagens recebidas desde a última chamada."""
        now = time.monotonic()
        if self.status == "connected":
            if now - self._last_hb >= HEARTBEAT:
                self._last_hb = now
                self.tx({"t": "hb"})
            if now - self.last_rx > NET_TIMEOUT:
                self.status = "closed"
                self.incoming.put({"t": "closed", "reason": "O anfitrião parou de responder."})
                self._kill()
        msgs = []
        while True:
            try:
                msgs.append(self.incoming.get_nowait())
            except queue.Empty:
                return msgs

    def close(self):
        if self.status in ("connecting", "connected"):
            self.tx({"t": "bye"})
            self.out.put(None)
        self._user_closed = True
        self.status = "closed"


class LocalLink:
    """Liga a interface do anfitrião (ou do modo solo) ao servidor, sem rede.
    Para o servidor ele se comporta como uma conexão (.send/.close);
    para a interface oferece .tx/.poll, igual ao RemoteClient."""

    def __init__(self, server):
        self.server = server
        self.incoming = queue.Queue()
        self.status = "connected"

    # lado do servidor
    def send(self, msg):
        self.incoming.put(msg)

    def close(self, graceful=False):
        pass

    # lado da interface
    def tx(self, msg):
        self.server.inbox.put(("msg", self, msg))

    def poll(self):
        msgs = []
        while True:
            try:
                msgs.append(self.incoming.get_nowait())
            except queue.Empty:
                return msgs


def local_ips():
    """Endereços IPv4 desta máquina na rede (sem o 127.x)."""
    ips = []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))       # não envia nada; só descobre a interface
        ips.append(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.append(info[4][0])
    except OSError:
        pass
    seen, result = set(), []
    for ip in ips:
        if ip not in seen and not ip.startswith("127.") and not ip.startswith("0."):
            seen.add(ip)
            result.append(ip)
    return result or ["127.0.0.1"]


def broadcast_targets():
    targets = ["255.255.255.255"]
    for ip in local_ips():
        parts = ip.split(".")
        if len(parts) == 4 and not ip.startswith("127."):
            targets.append(".".join(parts[:3] + ["255"]))
    return list(dict.fromkeys(targets))


def discover_rooms(timeout=1.2, targets=None, port=DISCOVERY_PORT):
    """Procura salas na rede local. Devolve [{ip, port, room, players, open}]."""
    rooms = []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    except OSError:
        return rooms
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.settimeout(0.25)
        for target in (targets or broadcast_targets()):
            try:
                s.sendto(DISCOVERY_PING, (target, port))
            except OSError:
                pass
        seen = set()
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            try:
                data, addr = s.recvfrom(2048)
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                info = json.loads(data.decode("utf-8"))
                if (not isinstance(info, dict) or info.get("t") != "room"
                        or info.get("v") != PROTOCOL):
                    continue
                tcp_port = info["port"]
                if (not isinstance(tcp_port, int) or isinstance(tcp_port, bool)
                        or not 1 <= tcp_port <= 65535):
                    continue
                key = (addr[0], tcp_port)
                if key in seen:
                    continue
                seen.add(key)
                players = info.get("players")
                rooms.append({
                    "ip": addr[0],
                    "port": tcp_port,
                    "room": clean_name(info.get("room"), "Sala", ROOM_MAX),
                    "players": players if isinstance(players, int) else 0,
                    "max": (info["max"] if isinstance(info.get("max"), int)
                            and not isinstance(info.get("max"), bool)
                            and 2 <= info["max"] <= MAX_PLAYERS else MAX_PLAYERS),
                    "open": bool(info.get("open")),
                })
            except (ValueError, KeyError, RecursionError):
                continue
    finally:
        s.close()
    return rooms


# ============================================================================
# Validação das mensagens da rede
# ============================================================================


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
                and _is_int(m["target"], 2, MAX_PLAYERS) and _is_int(m["decks"], 1, MAX_DECKS)
                and isinstance(m["replace"], bool)
                and isinstance(m["room"], str) and len(m["room"]) <= ROOM_MAX
                and isinstance(m["ips"], list) and all(isinstance(x, str) for x in m["ips"])
                and (m["port"] is None or _is_int(m["port"], 1, 65535)))
    except (KeyError, TypeError):
        return False


# ============================================================================
# Servidor da partida
# ============================================================================


def format_event(ev, viewer, names):
    """Texto do registro, na visão de quem está lendo (usa 'Você' para si)."""
    def nm(i):
        return "Você" if i == viewer else names[i]

    kind = ev[0]
    if kind == "start":
        return f"{nm(ev[1])} começa. Primeira carta: {RANK_SG[0]}."
    if kind == "play":
        return f"{nm(ev[1])} jogou {claim_text(ev[2], ev[3])}."
    if kind == "call":
        return f"{nm(ev[1])} gritou DUVIDO contra {nm(ev[2])}!"
    if kind == "verdict":
        head = "Era verdade! " if ev[1] else "Era mentira! "
        return f"{head}{nm(ev[2])} pega {cartas(ev[3])}."
    if kind == "win":
        return "Você venceu!" if ev[1] == viewer else f"{names[ev[1]]} venceu!"
    if kind == "left":
        if len(ev) > 2 and not ev[2]:
            return f"{names[ev[1]]} saiu da partida."
        return f"{names[ev[1]]} saiu. Um bot assumiu."
    return ""


class Seat:
    def __init__(self, name, kind, conn=None):
        self.name = name
        self.kind = kind          # "host", "human" ou "bot"
        self.conn = conn
        self.last_chat = 0.0
        self.left = False         # humano que saiu e foi trocado por um bot

    @property
    def is_human(self):
        return self.kind in ("host", "human")


class LorotaServer:
    """Sala + partida. Tudo roda na thread principal (chame update(dt) a cada
    quadro); as threads de rede só colocam mensagens em self.inbox."""

    def __init__(self, host_name="Jogador", rng=None, dt_scale=1.0):
        self.rng = rng or random.Random()
        self.dt_scale = dt_scale                    # >1 acelera o relógio (testes)
        self.inbox = queue.Queue()
        self.host_name = clean_name(host_name)
        self.room_name = clean_name("Sala de " + self.host_name, "Sala", ROOM_MAX)
        self.seats = []
        self.state = "lobby"                        # "lobby" ou "playing"
        self.target = DEFAULT_TARGET                # nº de jogadores da sala (os bots completam)
        self.decks = 1
        self.replace_bots = True                    # quem sair da partida é trocado por um bot?
        self.skill_idx = 1
        self.running = True

        self.listener = None
        self.port = None
        self.ips = []
        self.discovery_port = DISCOVERY_PORT
        self.pending = {}                           # conexões que ainda não mandaram "hello"
        self._last_hb = time.monotonic()

        # estado da partida
        self.game = None
        self.skill = 1.0
        self.phase = "lobby"      # turn | think | challenge | reveal | over
        self.phase_t = 0.0
        self.events = []
        self.result = None
        self.think_time = 1.0
        self.reveal_time = 3.4
        self.window_len = 4.5
        self.watchers = set()     # humanos que podem duvidar da jogada atual
        self.passed = set()       # quem já escolheu deixar passar
        self.skips = set()
        self.bot_challenger = None
        self.bot_challenge_time = 0.0

    # ------------------------------------------------------------ montagem
    def attach_host(self, link):
        self.seats = [Seat(self.host_name, "host", link)]
        self._broadcast_lobby()

    def listen(self, port=DEFAULT_PORT):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if os.name != "nt":
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("", port))
            sock.listen(8)
        except OSError:
            sock.close()
            raise
        self.listener = sock
        self.port = sock.getsockname()[1]
        self.ips = local_ips()
        threading.Thread(target=self._accept_loop, daemon=True).start()
        threading.Thread(target=self._discovery_loop, daemon=True).start()
        self._broadcast_lobby()

    def _normalize(self):
        """No saguão, mantém o número de lugares igual a `target`: bots completam o que falta
        e sobram só os bots mais novos. Humanos nunca são removidos."""
        if self.state != "lobby":
            return
        humans = sum(1 for x in self.seats if x.is_human)
        self.target = max(2, min(MAX_PLAYERS, max(self.target, humans)))
        while len(self.seats) < self.target:
            used = {x.name for x in self.seats}
            k = 1
            while f"Bot {k}" in used:
                k += 1
            self.seats.append(Seat(f"Bot {k}", "bot"))
        while len(self.seats) > self.target:
            for i in range(len(self.seats) - 1, 0, -1):
                if self.seats[i].kind == "bot":
                    del self.seats[i]
                    break
            else:
                break

    def set_target(self, n):
        if self.state != "lobby":
            return False
        self.target = max(2, min(MAX_PLAYERS, int(n)))
        self._broadcast_lobby()
        return True

    def set_decks(self, n):
        if self.state != "lobby":
            return False
        self.decks = max(1, min(MAX_DECKS, int(n)))
        self._broadcast_lobby()
        return True

    def set_replace(self, flag):
        if self.state != "lobby":
            return False
        self.replace_bots = bool(flag)
        self._broadcast_lobby()
        return True

    def add_bot(self):
        if self.state != "lobby" or len(self.seats) >= MAX_PLAYERS:
            return False
        self.target = len(self.seats) + 1
        self._broadcast_lobby()
        return True

    def remove_bot(self):
        if self.state != "lobby" or len(self.seats) <= 2:
            return False
        if not any(x.kind == "bot" for x in self.seats[1:]):
            return False
        self.target = len(self.seats) - 1
        self._broadcast_lobby()
        return True

    def close(self, reason="O anfitrião encerrou a sala."):
        if not self.running:
            return
        self.running = False
        for seat in self.seats:
            if isinstance(seat.conn, ServerConn):
                seat.conn.send({"t": "closed", "reason": reason})
                seat.conn.close(graceful=True)
        for conn in list(self.pending):
            conn.close()
        if self.listener is not None:
            try:
                self.listener.close()
            except OSError:
                pass

    # ------------------------------------------------- threads de rede
    def _accept_loop(self):
        self.listener.settimeout(0.5)
        while self.running:
            try:
                csock, addr = self.listener.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            conn = ServerConn(csock, addr, self.inbox)
            self.inbox.put(("new", conn, None))       # registra primeiro...
            conn.start()                              # ...e só depois começa a ler

    def _discovery_loop(self):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            if os.name != "nt":
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(("", self.discovery_port))
        except OSError:
            return                    # sem descoberta (porta ocupada); o IP manual funciona
        s.settimeout(0.5)
        while self.running:
            try:
                data, addr = s.recvfrom(256)
            except socket.timeout:
                continue
            except OSError:
                break
            if data.strip() != DISCOVERY_PING:
                continue
            humans = sum(1 for x in self.seats if x.is_human)
            reply = {"t": "room", "v": PROTOCOL, "room": self.room_name, "port": self.port,
                     "players": humans, "max": self.target,
                     "open": self.state == "lobby" and humans < self.target}
            try:
                s.sendto(json.dumps(reply).encode("utf-8"), addr)
            except OSError:
                pass
        s.close()

    # ------------------------------------------------------ laço principal
    def update(self, dt):
        dt *= self.dt_scale
        for _ in range(500):
            try:
                kind, conn, msg = self.inbox.get_nowait()
            except queue.Empty:
                break
            if kind == "new":
                if len(self.pending) >= 8 or not self.running:
                    conn.close()
                else:
                    self.pending[conn] = time.monotonic()
            elif kind == "closed":
                self._drop(conn)
            else:
                self._on_message(conn, msg)
        self._housekeeping()
        if self.state == "playing":
            self._tick(dt)

    def _housekeeping(self):
        now = time.monotonic()
        beat = now - self._last_hb >= HEARTBEAT
        if beat:
            self._last_hb = now
        for seat in list(self.seats):
            conn = seat.conn
            if isinstance(conn, ServerConn):
                if now - conn.last_rx > NET_TIMEOUT:
                    self._drop(conn)
                elif beat:
                    conn.send({"t": "hb"})
        for conn, since in list(self.pending.items()):
            if now - since > 5.0:
                self._drop(conn)

    def _chat(self, idx, text):
        """Mensagem de chat de um humano: limpa o texto e repassa a todos os humanos."""
        seat = self.seats[idx]
        if not seat.is_human or not isinstance(text, str):
            return
        now = time.monotonic()
        if now - seat.last_chat < CHAT_COOLDOWN:
            return
        text = "".join(ch for ch in text if ch.isprintable())[:CHAT_MAX].strip()
        if not text:
            return
        seat.last_chat = now
        msg = {"t": "chat", "idx": idx, "name": seat.name, "text": text}
        for other in self.seats:
            if other.is_human and other.conn is not None:
                other.conn.send(msg)

    def _seat_of(self, conn):
        for i, seat in enumerate(self.seats):
            if seat.conn is conn:
                return i
        return None

    def _reject(self, conn, reason):
        conn.send({"t": "reject", "reason": reason})
        conn.close(graceful=True)

    def _drop(self, conn):
        """Uma conexão acabou (ou foi derrubada)."""
        if self.pending.pop(conn, None) is not None:
            conn.close()
            return
        idx = self._seat_of(conn)
        if idx is None:
            return
        conn.close()
        if self.state == "lobby":
            del self.seats[idx]
            self._broadcast_lobby()
        else:
            self._human_left(idx)

    # ------------------------------------------------------------ mensagens
    def _on_message(self, conn, msg):
        t = msg.get("t")
        if not isinstance(t, str):
            return
        idx = self._seat_of(conn)
        if idx is None:
            if conn in self.pending and t == "hello":
                self._on_hello(conn, msg)
            return
        if t == "hb":
            return
        if t == "chat":
            self._chat(idx, msg.get("text"))
            return
        if t == "bye":
            if idx != 0:
                self._drop(conn)
            return
        if self.state == "lobby":
            if idx == 0:
                self._lobby_action(t, msg)
            return
        if t == "play":
            self._act_play(idx, msg)
        elif t == "challenge":
            if self.phase == "challenge" and idx in self.watchers and idx not in self.passed:
                self._do_challenge(idx)
        elif t == "pass":
            if self.phase == "challenge" and idx in self.watchers and idx not in self.passed:
                self.passed.add(idx)
                self._broadcast_state()
        elif t == "skip":
            if self.phase == "reveal" and self.phase_t > 0.5:
                self.skips.add(idx)
        elif t == "rematch":
            if self.phase == "over" and idx == 0:
                self._back_to_lobby()

    def _on_hello(self, conn, msg):
        self.pending.pop(conn, None)
        if msg.get("v") != PROTOCOL:
            self._reject(conn, "Versão do jogo incompatível. Use a mesma versão do jogo do anfitrião.")
            return
        if self.state != "lobby":
            self._reject(conn, "A partida já começou.")
            return
        humans = sum(1 for x in self.seats if x.is_human)
        if humans >= self.target or humans >= MAX_PLAYERS:
            self._reject(conn, "A sala está cheia.")
            return
        for i in range(len(self.seats) - 1, 0, -1):          # o novo jogador ocupa o lugar de um bot
            if self.seats[i].kind == "bot":
                del self.seats[i]
                break
        name = clean_name(msg.get("name"))
        used = {s.name for s in self.seats}
        base, k = name, 2
        while name in used:
            name = f"{base} {k}"
            k += 1
        humans = sum(1 for x in self.seats if x.is_human)
        self.seats.insert(humans, Seat(name, "human", conn))      # humanos antes dos bots
        self._broadcast_lobby()

    def _lobby_action(self, t, msg):
        if t == "add_bot":
            self.add_bot()
        elif t == "remove_bot":
            self.remove_bot()
        elif t == "replace":
            v = msg.get("v")
            if isinstance(v, bool):
                self.set_replace(v)
        elif t in ("players", "decks"):
            v = msg.get("n")
            if isinstance(v, int) and not isinstance(v, bool):
                if t == "players":
                    self.set_target(v)
                else:
                    self.set_decks(v)
        elif t == "skill":
            v = msg.get("idx")
            if isinstance(v, int) and not isinstance(v, bool) and 0 <= v < len(SKILLS):
                self.skill_idx = v
                self._broadcast_lobby()
        elif t == "kick":
            v = msg.get("seat")
            if (isinstance(v, int) and not isinstance(v, bool) and 1 <= v < len(self.seats)
                    and self.seats[v].kind == "human"):
                seat = self.seats.pop(v)
                seat.conn.send({"t": "closed", "reason": "Você foi removido da sala."})
                seat.conn.close(graceful=True)
                self._broadcast_lobby()
        elif t == "start":
            self._start_game()

    def _act_play(self, idx, msg):
        if self.phase != "turn" or self.game.current != idx:
            return
        raw = msg.get("cards")
        valid = isinstance(raw, list) and 1 <= len(raw) <= 4
        cards = []
        if valid:
            for item in raw:
                if (not isinstance(item, (list, tuple)) or len(item) != 3
                        or not all(isinstance(v, int) and not isinstance(v, bool) for v in item)
                        or not valid_card_values(item[0], item[1])
                        or not 0 <= item[2] < self.game.decks):
                    valid = False
                    break
                card = Card(item[0], item[1], item[2])
                if card in cards:
                    valid = False
                    break
                cards.append(card)
        if valid:
            hand = self.game.players[idx].hand
            valid = all(c in hand for c in cards)
        if not valid:
            self._send_state(idx)             # ressincroniza quem mandou algo estranho
            return
        self._do_play(idx, cards)

    # ----------------------------------------------------------- saguão
    def _lobby_msg(self, viewer):
        return {"t": "lobby", "you": viewer, "room": self.room_name, "port": self.port,
                "ips": self.ips, "skill": self.skill_idx,
                "target": self.target, "decks": self.decks, "replace": self.replace_bots,
                "players": [{"name": s.name, "kind": s.kind} for s in self.seats]}

    def _broadcast_lobby(self):
        self._normalize()
        for i, seat in enumerate(self.seats):
            if seat.conn is not None:
                seat.conn.send(self._lobby_msg(i))

    def _back_to_lobby(self):
        self.seats = [s for s in self.seats if not s.left]    # quem tinha saído não volta
        self.state = "lobby"
        self.phase = "lobby"
        self.game = None
        self._broadcast_lobby()

    # ----------------------------------------------------------- partida
    def _start_game(self):
        if self.state != "lobby" or len(self.seats) < 2:
            return
        self.game = Game([x.name for x in self.seats], self.rng, self.decks)
        self.skill = SKILLS[self.skill_idx][1]
        self.state = "playing"
        self.events = []
        self.result = None
        self.passed = set()
        self.watchers = set()
        self._event("start", self.game.current)
        self._begin_turn()

    def start_game(self):
        self._start_game()
        return self.state == "playing"

    def _event(self, *ev):
        self.events.append(ev)
        del self.events[:-30]

    def _set_phase(self, phase):
        self.phase = phase
        self.phase_t = 0.0

    def _begin_turn(self):
        self.result = None
        if self.seats[self.game.current].is_human:
            self._set_phase("turn")
        else:
            self.think_time = 0.9 + self.rng.random() * 0.9
            self._set_phase("think")
        self._broadcast_state()

    def _tick(self, dt):
        self.phase_t += dt
        if self.phase == "think":
            if self.phase_t >= self.think_time:
                idx = self.game.current
                self._do_play(idx, bot_pick_cards(self.game, idx, self.rng))
        elif self.phase == "challenge":
            if self.bot_challenger is not None and self.phase_t >= self.bot_challenge_time:
                self._do_challenge(self.bot_challenger)
            elif (self.bot_challenger is None and self.watchers
                  and self.watchers <= self.passed):
                self._finish_no_challenge()
            elif self.phase_t >= self.window_len:
                self._finish_no_challenge()
        elif self.phase == "reveal":
            humans = {i for i, s in enumerate(self.seats) if s.is_human}
            if self.phase_t >= self.reveal_time or (humans and humans <= self.skips):
                self._after_reveal()

    def _do_play(self, idx, cards):
        g = self.game
        g.play(cards)
        self._event("play", idx, len(cards), g.rank)
        self._start_challenge_window()

    def _start_challenge_window(self):
        g = self.game
        play = g.last
        n = len(self.seats)
        self.bot_challenger = None
        self.bot_challenge_time = 0.0
        self.passed = set()
        self.watchers = {i for i in range(n)
                         if i != play.player and self.seats[i].is_human}
        for k in range(1, n):                         # bots duvidam na ordem da mesa
            idx = (play.player + k) % n
            if self.seats[idx].is_human or g.players[idx].out:
                continue
            if bot_wants_challenge(g, idx, self.rng, self.skill):
                self.bot_challenger = idx
                self.bot_challenge_time = 0.9 + 0.5 * (k - 1) + self.rng.random() * 0.6
                break
        if self.watchers:
            self.window_len = 4.5
        else:
            self.window_len = max(1.5, self.bot_challenge_time + 0.1)
        self._set_phase("challenge")
        self._broadcast_state()

    def _do_challenge(self, challenger):
        g = self.game
        accused = g.last.player
        self._event("call", challenger, accused)
        res = g.challenge(challenger)
        self.result = res
        self._event("verdict", res.truthful, res.loser, res.taken)
        self.skips = set()
        self._set_phase("reveal")
        self._broadcast_state()

    def _finish_no_challenge(self):
        g = self.game
        g.accept()
        if g.winner is not None:
            self._finish_game()
            return
        g.advance()
        self._begin_turn()

    def _after_reveal(self):
        g = self.game
        if g.winner is not None:
            self._finish_game()
            return
        g.advance()
        self._begin_turn()

    def _finish_game(self):
        self._event("win", self.game.winner)
        self.result = None
        self._set_phase("over")
        self._broadcast_state()

    def _human_left(self, idx):
        """Um humano saiu no meio da partida: um bot assume as cartas dele ou, se o anfitrião
        escolheu assim, ele é eliminado e as cartas dele vão para a pilha."""
        seat = self.seats[idx]
        seat.left = True
        seat.conn = None
        self.watchers.discard(idx)
        self.passed.discard(idx)
        self.skips.discard(idx)
        if self.replace_bots or self.phase == "over":
            seat.kind = "bot"
            self._event("left", idx, True)
            if self.phase == "turn" and self.game.current == idx:
                self._begin_turn()
                return
            self._broadcast_state()
            return
        seat.kind = "gone"
        self.game.eliminate(idx)
        self._event("left", idx, False)
        if self.game.winner is not None:
            self._finish_game()
            return
        if self.phase == "turn" and self.game.current == idx:
            self.game.advance()
            self._begin_turn()
            return
        self._broadcast_state()

    # ------------------------------------------------------------- visões
    def _view(self, viewer):
        g = self.game
        names = [s.name for s in self.seats]
        last = None
        if g.last:
            last = {"player": g.last.player, "n": len(g.last.cards), "rank": g.last.rank}
        result = None
        if self.phase == "reveal" and self.result:
            r = self.result
            result = {"cards": [[c.rank, c.suit, c.deck] for c in r.play.cards], "rank": r.play.rank,
                      "player": r.play.player, "challenger": r.challenger,
                      "truthful": r.truthful, "loser": r.loser, "taken": r.taken}
        in_window = self.phase == "challenge"
        return {
            "t": "state",
            "phase": self.phase,
            "you": viewer,
            "host": viewer == 0,
            "players": [{"name": s.name, "count": len(g.players[i].hand),
                         "bot": s.kind == "bot", "left": s.left, "out": g.players[i].out}
                        for i, s in enumerate(self.seats)],
            "current": g.current,
            "rank": g.rank,
            "hand": [[c.rank, c.suit, c.deck] for c in g.players[viewer].hand],   # só a sua mão
            "pile": len(g.pile),
            "last": last,                      # só quantas cartas e o que foi dito
            "result": result,                  # cartas reveladas só depois da dúvida
            "can_challenge": in_window and viewer in self.watchers and viewer not in self.passed,
            "passed": in_window and viewer in self.passed,
            "elapsed": round(self.phase_t, 3),
            "window": self.window_len,
            "winner": g.winner if self.phase == "over" else None,
            "log": [format_event(ev, viewer, names) for ev in self.events[-8:]],
        }

    def _send_state(self, idx):
        seat = self.seats[idx]
        if seat.is_human and seat.conn is not None:
            seat.conn.send(self._view(idx))

    def _broadcast_state(self):
        for i in range(len(self.seats)):
            self._send_state(i)


# ============================================================================
# Fontes, botões e sliders
# ============================================================================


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


def draw_button(surf, rect, text, font, color, enabled=True, mouse=None):
    hover = enabled and mouse is not None and rect.collidepoint(mouse)
    col = color if enabled els... (88 KB restante(s))