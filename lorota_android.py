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
           "Oito", "Nove", "Dez", "Valete", "Rainha", "Rei"]


RANK_PL = ["Ases", "Dois", "Três", "Quatros", "Cincos", "Seis", "Setes",
           "Oitos", "Noves", "Dezes", "Valetes", "Rainhas", "Reis"]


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


MIN_CARDS = 7                   # cartas por jogador no começo da partida (mínimo)


MAX_CARDS = 28                  # cartas por jogador no começo da partida (máximo)


DEFAULT_CARDS = 13              # cartas por jogador numa sala nova


MAX_DECKS = -(-MAX_PLAYERS * MAX_CARDS // DECK_SIZE)    # baralhos para dar MAX_CARDS a MAX_PLAYERS jogadores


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
    """Ex.: '1 Rainha', '3 Reis'."""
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

    def __init__(self, names=4, rng=None, cards=13):
        if isinstance(names, int):
            names = ["Você"] + [f"Bot {i}" for i in range(1, names)]
        self.rng = rng or random.Random()
        self.players = [Player(n) for n in names]
        count = len(self.players)

        # Cada jogador começa com "cards" cartas. Usa-se quantos baralhos forem precisos para dar
        # isso a todos; o que sobrar fica fora da partida.
        self.cards = max(MIN_CARDS, min(MAX_CARDS, int(cards)))
        self.decks = min(MAX_DECKS, max(1, -(-count * self.cards // DECK_SIZE)))
        deck = []
        for d in range(self.decks):
            deck += [Card(r, s, d) for r in range(13) for s in range(4)]
            deck += [Card(JOKER_RANK, s, d) for s in JOKER_SUITS]   # 2 curingas por baralho
        self.rng.shuffle(deck)
        for i, p in enumerate(self.players):
            p.hand = deck[i * self.cards:(i + 1) * self.cards]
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
                and _is_int(m["target"], 2, MAX_PLAYERS) and _is_int(m["cards"], MIN_CARDS, MAX_CARDS)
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
        self.cards = DEFAULT_CARDS                  # cartas por jogador no começo da partida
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

    def set_cards(self, n):
        if self.state != "lobby":
            return False
        self.cards = max(MIN_CARDS, min(MAX_CARDS, int(n)))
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
        elif t in ("players", "cards"):
            v = msg.get("n")
            if isinstance(v, int) and not isinstance(v, bool):
                if t == "players":
                    self.set_target(v)
                else:
                    self.set_cards(v)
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
                "target": self.target, "cards": self.cards, "replace": self.replace_bots,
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
        self.game = Game([x.name for x in self.seats], self.rng, self.cards)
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
    col = color if enabled else (88, 100, 94)
    if hover:
        col = tuple(min(255, int(c * 1.15) + 12) for c in col)
    pygame.draw.rect(surf, (0, 0, 0), rect.move(0, 4), border_radius=14)
    pygame.draw.rect(surf, col, rect, border_radius=14)
    pygame.draw.rect(surf, WHITE if enabled else (140, 150, 145), rect, width=2, border_radius=14)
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


# ============================================================================
# Configurações salvas
# ============================================================================


def script_dir():
    """Pasta onde este arquivo está (lá fica salva a configuração)."""
    try:
        return os.path.dirname(os.path.abspath(__file__))
    except NameError:
        return os.getcwd()


def config_path():
    return os.path.join(script_dir(), "lorota_mobile_config.json")


def load_config():
    try:
        with open(config_path(), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_config(data):
    try:
        with open(config_path(), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except OSError:
        pass


# ============================================================================
# Naipes e cartas (desenhados por código)
# ============================================================================


SUIT_SS = 4                         # naipes são desenhados 4x maiores e reduzidos: bordas suaves
JOKER_DARK = (28, 28, 34)
JOKER_GOLD = (244, 196, 48)
JOKER_GOLD_D = (150, 100, 10)
JOKER_BOX = (20, 120, 985, 690)    # área do chapéu dentro do quadro 1024x1024 de desenho


def draw_suit_shape(surf, suit, cx, cy, s, color):
    """Desenha um naipe com formas simples. s = meia altura."""
    def circ(x, y, r):
        pygame.draw.circle(surf, color, (int(x), int(y)), max(1, int(r)))

    def poly(pts):
        pygame.draw.polygon(surf, color, [(int(x), int(y)) for x, y in pts])

    if suit == DIAMONDS:
        poly([(cx, cy - s), (cx + 0.72 * s, cy), (cx, cy + s), (cx - 0.72 * s, cy)])
    elif suit == HEARTS:
        circ(cx - 0.5 * s, cy - 0.38 * s, 0.56 * s)
        circ(cx + 0.5 * s, cy - 0.38 * s, 0.56 * s)
        poly([(cx - 1.0 * s, cy - 0.2 * s), (cx + 1.0 * s, cy - 0.2 * s), (cx, cy + s)])
    elif suit == SPADES:
        circ(cx - 0.5 * s, cy + 0.22 * s, 0.56 * s)
        circ(cx + 0.5 * s, cy + 0.22 * s, 0.56 * s)
        poly([(cx, cy - s), (cx - 1.04 * s, cy + 0.05 * s), (cx + 1.04 * s, cy + 0.05 * s)])
        poly([(cx, cy + 0.1 * s), (cx - 0.38 * s, cy + s), (cx + 0.38 * s, cy + s)])
    else:
        circ(cx, cy - 0.5 * s, 0.5 * s)
        circ(cx - 0.55 * s, cy + 0.2 * s, 0.5 * s)
        circ(cx + 0.55 * s, cy + 0.2 * s, 0.5 * s)
        circ(cx, cy - 0.05 * s, 0.4 * s)                      # fecha o vão entre as três bolas
        poly([(cx, cy - 0.1 * s), (cx - 0.34 * s, cy + s), (cx + 0.34 * s, cy + s)])


def _bezier(p, t):
    (x0, y0), (x1, y1), (x2, y2), (x3, y3) = p
    u = 1 - t
    return (u ** 3 * x0 + 3 * u * u * t * x1 + 3 * u * t * t * x2 + t ** 3 * x3,
            u ** 3 * y0 + 3 * u * u * t * y1 + 3 * u * t * t * y2 + t ** 3 * y3)


def _joker_horn(surf, p, color, w0=190, w1=46, n=40):
    """Uma ponta curva do chapéu (larga na base, fina na ponta); devolve onde fica o guizo."""
    pts = [_bezier(p, i / float(n)) for i in range(n + 1)]
    left, right = [], []
    for i, (x, y) in enumerate(pts):
        a, b = pts[max(0, i - 1)], pts[min(n, i + 1)]
        dx, dy = b[0] - a[0], b[1] - a[1]
        length = (dx * dx + dy * dy) ** 0.5 or 1.0
        nx, ny = -dy / length, dx / length
        w = (w0 + (w1 - w0) * (i / float(n)) ** 0.8) / 2.0
        left.append((int(x + nx * w), int(y + ny * w)))
        right.append((int(x - nx * w), int(y - ny * w)))
    poly = left + right[::-1]
    pygame.draw.polygon(surf, color, poly)
    pygame.draw.polygon(surf, JOKER_DARK, poly, 14)
    return pts[-1]


def make_joker_hat(which):
    """Chapéu de bobo da corte: which 0 = pontas vermelhas, 1 = pontas pretas.
    Devolve uma imagem já recortada (a proporção é mantida ao redimensionar)."""
    horn = CARD_RED if which == 0 else JOKER_DARK
    big = pygame.Surface((1024, 1024), pygame.SRCALPHA)
    tips = (
        _joker_horn(big, ((372, 700), (300, 380), (110, 270), (90, 470)), horn),
        _joker_horn(big, ((652, 700), (724, 380), (914, 270), (934, 470)), horn),
        _joker_horn(big, ((512, 700), (462, 400), (520, 120), (690, 190)), horn, w0=170),
    )
    for x, y in tips:                                    # guizos dourados
        x, y, r = int(x), int(y), 62
        pygame.draw.circle(big, JOKER_GOLD, (x, y), r)
        pygame.draw.circle(big, JOKER_DARK, (x, y), r, 14)
        pygame.draw.ellipse(big, (255, 236, 150), (int(x - r * .55), int(y - r * .6), int(r * .45), int(r * .45)))
        pygame.draw.line(big, JOKER_GOLD_D, (x - r + 14, y + 6), (x + r - 14, y + 6), 7)
    pygame.draw.rect(big, JOKER_DARK, (245, 640, 534, 160), border_radius=60)          # faixa
    pygame.draw.rect(big, (30, 30, 38), (262, 656, 500, 128), border_radius=48)
    for i in range(5):                                                                    # losangos
        cx = 330 + i * 91
        color = JOKER_GOLD if i % 2 == 0 else CARD_RED
        pygame.draw.polygon(big, color, [(cx, 690), (cx + 28, 720), (cx, 750), (cx - 28, 720)])
    x, y, w, h = JOKER_BOX
    return big.subsurface(pygame.Rect(x, y, w, h)).copy()


# ----------------------------------------------------------------------------
# Figuras do Valete, da Rainha e do Rei (desenhadas por código)
# ----------------------------------------------------------------------------

COURT_SS = 8                       # a figura é desenhada 8x maior e depois reduzida (serrilhado some)
COURT_W, COURT_H = 24, 76          # tamanho final da moldura, em pixels
COURT_POS = (24, 14)               # onde a moldura fica dentro da carta de 72 x 104 (centralizada)
COURT_GRID_W = 28                  # largura da grade em que o busto é desenhado (2 de cada lado são cortados)

C_OUT = (34, 28, 36)               # contorno
C_BG = (255, 244, 214)             # fundo da moldura
C_SKIN = (248, 212, 176)
C_SKIN_D = (206, 150, 116)
C_GOLD = (240, 192, 52)
C_GOLD_D = (178, 128, 24)
C_WHITE = (246, 244, 238)
C_JEWEL = (214, 36, 52)


def _court_half(rank, suit_red):
    """Meio corpo (busto) da figura, de cabeça para cima, numa grade de 28 x 38 unidades."""
    s = COURT_SS
    surf = pygame.Surface((COURT_GRID_W * s, 38 * s), pygame.SRCALPHA)
    lw = max(1, int(round(0.5 * s)))
    cloth = (196, 30, 46) if suit_red else (36, 64, 150)
    cloth_d = (140, 20, 34) if suit_red else (22, 40, 100)
    hair = (200, 138, 48) if suit_red else (74, 44, 28)

    def pts(p):
        return [(int(x * s), int(y * s)) for x, y in p]

    def poly(p, fill, line=True):
        q = pts(p)
        pygame.draw.polygon(surf, fill, q)
        if line:
            pygame.draw.polygon(surf, C_OUT, q, lw)

    def ell(x, y, w, h, fill, line=True):
        r = (int(x * s), int(y * s), int(w * s), int(h * s))
        pygame.draw.ellipse(surf, fill, r)
        if line:
            pygame.draw.ellipse(surf, C_OUT, r, lw)

    def dot(x, y, r, fill, line=False):
        pygame.draw.circle(surf, fill, (int(x * s), int(y * s)), max(1, int(r * s)))
        if line:
            pygame.draw.circle(surf, C_OUT, (int(x * s), int(y * s)), max(1, int(r * s)), max(1, lw // 2))

    def seg(a, b, w=0.5, color=C_OUT):
        pygame.draw.line(surf, color, (int(a[0] * s), int(a[1] * s)), (int(b[0] * s), int(b[1] * s)),
                         max(1, int(w * s)))

    pygame.draw.rect(surf, C_BG, (0, 0, COURT_GRID_W * s, 38 * s))

    def shoulders():
        poly([(1, 38), (2.5, 30), (8, 26), (20, 26), (25.5, 30), (27, 38)], cloth)
        seg((4, 36), (5.5, 31.5), 0.7, C_GOLD)                       # galão dourado nos ombros
        seg((24, 36), (22.5, 31.5), 0.7, C_GOLD)
        poly([(11.4, 20.5), (16.6, 20.5), (17.2, 27), (10.8, 27)], C_SKIN)

    def face(x=9.2, w=9.6):
        ell(x, 10.5, w, 12, C_SKIN)

    def eyes(brows=True):
        dot(11.6, 15.2, 0.6, C_OUT)
        dot(16.4, 15.2, 0.6, C_OUT)
        if brows:
            seg((10.4, 13.5), (12.8, 13.7), 0.55)
            seg((15.2, 13.7), (17.6, 13.5), 0.55)
        seg((14, 15.6), (13.5, 17.6), 0.35, C_SKIN_D)                 # nariz

    if rank == 12:                                                    # ---- REI
        ell(8.2, 9.5, 11.6, 13, hair)
        shoulders()
        poly([(8, 26), (14, 29.8), (20, 26), (22.8, 27.6), (14, 33.6), (5.2, 27.6)], C_WHITE)   # arminho
        for x, y in ((9.5, 28.2), (14, 31.2), (18.5, 28.2), (7.6, 27.6), (20.4, 27.6)):
            dot(x, y, 0.45, C_OUT)
        face()
        poly([(9, 16.5), (10.8, 19.8), (14, 19), (17.2, 19.8), (19, 16.5),
              (18.6, 23), (14, 26.6), (9.4, 23)], (232, 232, 226))    # barba
        poly([(10.6, 18.4), (14, 17.5), (17.4, 18.4), (16.2, 19.7), (14, 18.8), (11.8, 19.7)], (214, 214, 208))
        eyes()
        poly([(8.6, 11.6), (19.4, 11.6), (19.4, 13.4), (8.6, 13.4)], C_GOLD_D)                  # faixa da coroa
        poly([(8.6, 11.6), (7.8, 4.6), (11.2, 8), (14, 3.6), (16.8, 8), (20.2, 4.6), (19.4, 11.6)], C_GOLD)
        for x, y in ((7.8, 4.4), (14, 3.4), (20.2, 4.4)):
            dot(x, y, 0.95, C_JEWEL, True)
        dot(14, 12.5, 0.7, (60, 110, 220), True)
        seg((14, 2.6), (14, 0.5), 0.6, C_GOLD_D)                      # cruz
        seg((13, 1.4), (15, 1.4), 0.6, C_GOLD_D)
    elif rank == 11:                                                  # ---- DAMA
        poly([(7.4, 11), (20.6, 11), (22.2, 27.5), (5.8, 27.5)], hair)
        ell(7.6, 8.6, 12.8, 9, hair)
        shoulders()
        poly([(10, 26.2), (18, 26.2), (14, 32), (10, 26.2)], C_SKIN, False)                     # decote
        poly([(5.4, 31), (9, 25.6), (10, 26.6), (9.4, 33)], cloth_d)                            # gola
        poly([(22.6, 31), (19, 25.6), (18, 26.6), (18.6, 33)], cloth_d)
        for i in range(7):                                                                      # colar de pérolas
            t = i / 6.0
            dot(10.4 + 7.2 * t, 26.6 + 2.6 * math.sin(math.pi * t), 0.65, C_WHITE, True)
        poly([(5.8, 27), (9.4, 24), (9.6, 31), (6.4, 33)], hair)                                # cabelo sobre o ombro
        poly([(22.2, 27), (18.6, 24), (18.4, 31), (21.6, 33)], hair)
        face(9.4, 9.2)
        poly([(9, 11.8), (14, 9.8), (19, 11.8), (19.2, 16.4), (17.4, 13.8), (14, 12.4), (10.6, 13.8), (8.8, 16.4)],
             hair, False)                                                                       # franja
        dot(11.7, 15.4, 0.6, C_OUT)
        dot(16.3, 15.4, 0.6, C_OUT)
        seg((10.6, 14.4), (12.6, 14.5), 0.4)
        seg((15.4, 14.5), (17.4, 14.4), 0.4)
        seg((14, 15.8), (13.6, 17.6), 0.35, C_SKIN_D)
        dot(10.9, 17.8, 1.0, (244, 172, 154))                                                   # bochechas
        dot(17.1, 17.8, 1.0, (244, 172, 154))
        pygame.draw.ellipse(surf, (200, 40, 60), (int(12.6 * s), int(18.8 * s), int(2.8 * s), int(1.3 * s)))
        poly([(9.4, 10.8), (18.6, 10.8), (18.6, 12.2), (9.4, 12.2)], C_GOLD_D)                  # tiara
        poly([(9.4, 10.8), (9.2, 6.6), (11.8, 9), (14, 5), (16.2, 9), (18.8, 6.6), (18.6, 10.8)], C_GOLD)
        for x, y in ((9.2, 6.4), (14, 4.8), (18.8, 6.4)):
            dot(x, y, 0.85, C_WHITE, True)
        dot(14, 11.5, 0.65, C_JEWEL, True)
    else:                                                             # ---- VALETE
        poly([(8.2, 11), (19.8, 11), (20.2, 21), (7.8, 21)], hair)
        shoulders()
        poly([(9, 26), (14, 31), (19, 26), (21.2, 27.2), (14, 34.4), (6.8, 27.2)], C_WHITE)     # gola de renda
        dot(14, 35.6, 0.75, C_GOLD, True)
        dot(14, 37.4, 0.6, C_GOLD, True)
        face()
        poly([(8.4, 13), (10, 13), (10, 18), (8.8, 18.6)], hair, False)                         # costeletas
        poly([(19.6, 13), (18, 13), (18, 18), (19.2, 18.6)], hair, False)
        eyes()
        seg((12.4, 19), (14, 19.5), 0.4, (170, 60, 60))                                         # sorriso leve
        seg((14, 19.5), (15.6, 19), 0.4, (170, 60, 60))
        poly([(17.6, 7.4), (20, 3.2), (24.6, 1.2), (23.4, 5), (20.8, 9)], C_WHITE)              # pluma
        seg((17.8, 7.8), (23.6, 1.8), 0.4, C_GOLD_D)
        poly([(8.2, 12.2), (8.6, 8.4), (11, 6.2), (14, 5.6), (17, 6.2), (19.4, 8.4), (19.8, 12.2)], cloth)   # boné
        poly([(7.2, 11.2), (20.8, 11.2), (21, 13), (7, 13)], cloth_d)                                         # aba
        seg((8.4, 9.6), (19.6, 9.6), 0.5, C_GOLD)
    return surf


def make_court_figure(rank, suit_red, color):
    """Moldura com a figura (rank 10 = Valete, 11 = Rainha, 12 = Rei): metade de cima e a mesma
    metade de cabeça para baixo, como nas cartas de baralho de verdade. Já vem no tamanho final."""
    s = COURT_SS
    big = pygame.Surface((COURT_W * s, COURT_H * s), pygame.SRCALPHA)
    half = _court_half(rank, suit_red)
    cut = (COURT_W - COURT_GRID_W) * s // 2          # negativo: corta as laterais do busto
    big.blit(half, (cut, 0))
    big.blit(pygame.transform.rotate(half, 180), (cut, 38 * s))
    pygame.draw.line(big, color, (0, 38 * s), (COURT_W * s, 38 * s), max(1, s // 3))
    pygame.draw.rect(big, color, (0, 0, COURT_W * s, COURT_H * s), max(1, int(1.1 * s)))
    return pygame.transform.smoothscale(big, (COURT_W, COURT_H))


class CardArt:
    """Gera (e guarda em cache) as imagens das cartas. Os naipes são desenhados por código."""

    def __init__(self):
        self.f_rank = make_font(20, True)
        self.f_side = make_font(13, True)
        self._faces = {}
        self._suit_cache = {}
        self._joker_base = {}
        self.back = self._make_back()
        self.small_back = pygame.transform.smoothscale(self.back, (34, 49))

    def suit_image(self, suit, size):
        """Naipe (ou chapéu do curinga) desenhado por código, dentro de um quadrado size x size."""
        img = self._suit_cache.get((suit, size))
        if img is None:
            if suit in JOKER_SUITS:
                img = self._joker_image(suit, size)
            else:
                big = pygame.Surface((size * SUIT_SS, size * SUIT_SS), pygame.SRCALPHA)
                color = CARD_RED if suit in (HEARTS, DIAMONDS) else INK
                mid = size * SUIT_SS / 2.0
                draw_suit_shape(big, suit, mid, mid, 0.45 * size * SUIT_SS, color)
                img = pygame.transform.smoothscale(big, (size, size))
            self._suit_cache[(suit, size)] = img
        return img

    def _joker_image(self, suit, size):
        base = self._joker_base.get(suit)
        if base is None:
            base = self._joker_base[suit] = make_joker_hat(JOKER_SUITS.index(suit))
        w, h = base.get_size()
        k = size / float(max(w, h))
        return pygame.transform.smoothscale(base, (max(1, int(round(w * k))), max(1, int(round(h * k)))))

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
        surf = pygame.Surface((w, h), pygame.SRCALPHA)
        pygame.draw.rect(surf, (250, 250, 245), (0, 0, w, h), border_radius=9)
        pygame.draw.rect(surf, (70, 70, 75), (0, 0, w, h), width=2, border_radius=9)
        if card.rank == JOKER_RANK:                      # curinga: chapéu de bobo da corte no centro e "JOKER" nas laterais
            self._blit_suit(surf, card.suit, w // 2, h // 2, 48)
            color = CARD_RED if card.suit == JOKER_SUITS[0] else INK
            side = pygame.transform.rotate(self.f_side.render("JOKER", True, color), 90)
            sw, sh = side.get_size()
            surf.blit(side, (4, 6))
            surf.blit(pygame.transform.rotate(side, 180), (w - 4 - sw, h - 6 - sh))
            return surf
        color = CARD_RED if card.suit in (HEARTS, DIAMONDS) else INK
        court = card.rank >= 10                          # Valete, Rainha e Rei têm figura no lugar do naipe grande
        if court:
            surf.blit(make_court_figure(card.rank, card.suit in (HEARTS, DIAMONDS), color), COURT_POS)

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


# ============================================================================
# Entrada de texto
# ============================================================================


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


# ============================================================================
# Sessão: solo, criar/entrar em sala
# ============================================================================


class SessaoMixin:
    """Ligação do App com a rede: partida solo, criar/entrar em sala e mensagens recebidas."""

    def shutdown_network(self):
        if self.server is not None:
            self.server.close()
        if isinstance(self.link, RemoteClient):
            self.link.close()
        self.server = None
        self.link = None
        self.mode = None
        self.lobby = None
        self.view = None
        self.hand = []
        self.selected = set()

    def drop_link(self):
        if isinstance(self.link, RemoteClient):
            self.link.close()
        self.link = None
        self.mode = None

    def leave_to_menu(self, notice=None):
        self.shutdown_network()
        self.chat.clear()
        self.stop_chat()
        self.goto(SC_MENU)
        if notice:
            self.set_notice(notice)

    def quit(self):
        self.shutdown_network()
        self.running = False

    def start_solo(self):
        self.shutdown_network()
        self.chat.clear()
        self.stop_chat()
        srv = LorotaServer(self.fields["name"], self.rng)
        srv.target = self.num_players
        srv.cards = self.num_cards
        link = LocalLink(srv)
        srv.attach_host(link)
        srv.skill_idx = self.skill_idx
        srv.start_game()
        self.server, self.link, self.mode = srv, link, "solo"
        self.pump()

    def host_room(self):
        self.kb_open = False
        name = clean_name(self.fields["name"])
        try:
            port = int(self.fields["port"])
        except ValueError:
            port = 0
        if not 1024 <= port <= 65535:
            self.set_notice("Use uma porta entre 1024 e 65535.")
            return
        self.shutdown_network()
        srv = LorotaServer(name, self.rng)
        link = LocalLink(srv)
        srv.attach_host(link)
        try:
            srv.listen(port)
        except OSError as ex:
            srv.close()
            self.set_notice(f"Não foi possível abrir a porta {port}: {ex.strerror or ex}")
            return
        self.server, self.link, self.mode = srv, link, "host"
        self.save_cfg()
        self.pump()
        self.goto(SC_LOBBY)

    def join_room(self):
        if isinstance(self.link, RemoteClient):
            return
        self.kb_open = False
        host = self.fields["host"].strip()
        if not host:
            self.set_notice("Digite o IP do anfitrião (ou escolha uma sala da lista).")
            return
        try:
            port = int(self.fields["port"])
        except ValueError:
            port = 0
        if not 1 <= port <= 65535:
            self.set_notice("Porta inválida.")
            return
        self.shutdown_network()
        self.link = RemoteClient(host, port, clean_name(self.fields["name"]))
        self.mode = "client"
        self.save_cfg()
        self.set_notice("Conectando...", err=False)

    def search_rooms(self):
        if self.searching:
            return
        self.searching = True

        def work():
            try:
                self.found_rooms = discover_rooms(1.2)
            finally:
                self.searching = False

        threading.Thread(target=work, daemon=True).start()

    def pump(self):
        """Processa as mensagens que o servidor mandou para este jogador."""
        if self.link is None:
            return
        for msg in self.link.poll():
            if self.link is None:
                break
            self.on_message(msg)

    def on_message(self, m):
        t = m.get("t")
        if t == "lobby":
            if valid_lobby(m):
                self.lobby = m
                self.view = None
                self.hand = []
                self.selected.clear()
                if self.screen_id != SC_LOBBY:
                    self.goto(SC_LOBBY)
        elif t == "state":
            if valid_state(m):
                if self.view is None or self.view["phase"] != m["phase"]:
                    self.skipped = False
                self.view = m
                self.view_t = 0.0
                self.hand = [Card(*c) for c in m["hand"]]
                self.selected &= set(self.hand)
                if not self.my_turn(m):
                    self.selected.clear()
                if self.screen_id != SC_GAME:
                    self.goto(SC_GAME)
        elif t == "chat":
            if valid_chat(m):
                self.chat.append({"idx": m["idx"], "name": m["name"], "text": m["text"]})
                del self.chat[:-CHAT_KEEP]
        elif t == "reject":
            self.set_notice(str(m.get("reason", "Entrada recusada."))[:120])
            self.drop_link()
        elif t == "closed":
            self.leave_to_menu(str(m.get("reason", "Conexão encerrada."))[:120])


# ============================================================================
# Chat
# ============================================================================


class ChatMixin:
    """Chat das partidas em rede (saguão e jogo)."""

    def chat_available(self):
        return (self.mode in ("host", "client") and self.screen_id in (SC_LOBBY, SC_GAME)
                and self.link is not None and not self.confirm_exit)

    def chat_rect(self):
        if self.screen_id == SC_GAME:
            return pygame.Rect(978, 196, 272, 232)
        return pygame.Rect(250, 548, 690, 164)

    def chat_input_rect(self):
        r = self.chat_rect()
        return pygame.Rect(r.x + 8, r.bottom - 36, r.w - 16, 28)

    def start_chat(self):
        if not self.chat_available():
            return
        self.chat_typing = True
        self.focus = "chat"
        self.kb_open = True
        self.kb_shift = not self.fields["chat"]

    def stop_chat(self):
        self.chat_typing = False
        if self.focus == "chat":
            self.kb_open = False

    def send_chat(self):
        text = self.fields["chat"].strip()
        self.fields["chat"] = ""
        if text and self.link is not None:
            self.link.tx({"t": "chat", "text": text[:CHAT_MAX]})
        self.stop_chat()

    def chat_my_index(self):
        if self.screen_id == SC_GAME and self.view is not None:
            return self.view["you"]
        if self.lobby is not None:
            return self.lobby["you"]
        return -1

    def handle_chat_event(self, e):
        """Eventos do chat (antes do resto). Devolve True se consumiu o evento."""
        if not self.chat_available():
            if self.chat_typing:
                self.stop_chat()
            return False
        if self.chat_typing and e.type == pygame.KEYDOWN:
            key = e.key
            if key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                self.send_chat()
            elif key == pygame.K_ESCAPE:
                self.fields["chat"] = ""
                self.stop_chat()
            elif key == pygame.K_BACKSPACE:
                self.fields["chat"] = self.fields["chat"][:-1]
            else:
                ch = getattr(e, "unicode", "")
                if (isinstance(ch, str) and len(ch) == 1 and ch.isprintable()
                        and len(self.fields["chat"]) < CHAT_MAX):
                    self.fields["chat"] += ch
            return True
        if e.type == pygame.KEYDOWN:
            if e.key == pygame.K_t:
                self.start_chat()
                return True
            return False
        if e.type == pygame.MOUSEBUTTONDOWN and getattr(e, "button", 1) == 1:
            if self.chat_typing and self.kb_open:
                for rect, tok, _label in self.kb_keys():
                    if rect.collidepoint(e.pos):
                        self.kb_press(tok)
                        return True
                if self.kb_panel().collidepoint(e.pos):
                    return True
            if self.chat_rect().collidepoint(e.pos):
                self.start_chat()
                return True
            if self.chat_typing:
                self.stop_chat()
        return False

    def draw_chat(self, s):
        if not self.chat_available() and not self.chat_typing:
            return
        if self.mode not in ("host", "client") or self.screen_id not in (SC_LOBBY, SC_GAME):
            return
        r = self.chat_rect()
        pygame.draw.rect(s, (10, 56, 38), r, border_radius=14)
        pygame.draw.rect(s, GOLD if self.chat_typing else (60, 125, 92), r,
                         width=3 if self.chat_typing else 2, border_radius=14)
        hint = "toque para escrever"
        draw_text(s, "Chat", self.f_small, GOLD, (r.x + 12, r.y + 6))
        draw_text(s, hint, self.f_small, DIM, (r.right - 12, r.y + 6), "topright")
        line_h = 20
        inp = self.chat_input_rect()
        top = r.y + 32
        cap = max(1, (inp.y - 4 - top) // line_h)
        me = self.chat_my_index()
        lines = []
        for m in self.chat[-12:]:
            prefix = m["name"] + ": "
            wrapped = wrap_text(self.f_log, prefix + m["text"], r.w - 24)
            for i, w in enumerate(wrapped):
                lines.append((m["idx"] == me, i == 0, w))
        for i, (mine, first, text) in enumerate(lines[-cap:]):
            draw_text(s, text, self.f_log, GOLD if mine and first else WHITE,
                      (r.x + 12, top + i * line_h))
        pygame.draw.rect(s, (6, 40, 28), inp, border_radius=8)
        pygame.draw.rect(s, GOLD if self.chat_typing else (60, 125, 92), inp, width=1, border_radius=8)
        if self.chat_typing:
            text = self.fields["chat"] + ("|" if int(time.monotonic() * 2) % 2 == 0 else " ")
            while self.f_log.size(text)[0] > inp.w - 16 and len(text) > 1:
                text = text[1:]
            draw_text(s, text, self.f_log, WHITE, (inp.x + 8, inp.centery), "midleft")
        else:
            draw_text(s, "mensagem...", self.f_log, (120, 170, 145), (inp.x + 8, inp.centery), "midleft")

    def draw_chat_keyboard(self, s):
        """No celular: teclado do chat e o que está sendo digitado, acima dele."""
        if not (self.kb_open and self.focus == "chat"):
            return
        panel = self.kb_panel()
        bar = pygame.Rect(40, panel.y - 40, W - 80, 34)
        pygame.draw.rect(s, (6, 40, 28), bar, border_radius=10)
        pygame.draw.rect(s, GOLD, bar, width=2, border_radius=10)
        text = self.fields["chat"] + "|"
        while self.f_txt.size(text)[0] > bar.w - 24 and len(text) > 1:
            text = text[1:]
        draw_text(s, text, self.f_txt, WHITE, (bar.x + 12, bar.centery), "midleft")
        self.draw_keyboard(s)


# ============================================================================
# Tela e toque
# ============================================================================


class JanelaMixin:
    """Janela, escala proporcional, tela cheia e tradução de mouse/toque para a tela lógica."""

    def open_window(self):
        """Abre a tela cheia do celular."""
        try:
            return pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
        except pygame.error:
            return pygame.display.set_mode((W, H))

    def to_logical(self, pos):
        """Posição na janela -> posição no jogo (1280x720)."""
        r, k = self.view_rect, self.view_scale
        return (int((pos[0] - r.x) / k), int((pos[1] - r.y) / k))

    def mouse_pos(self):
        """No toque não há destaque de botão sob o dedo."""
        return (-9999, -9999)

    def translate(self, e):
        """Traduz um evento do pygame em evento do jogo (ou None para ignorar)."""
        t = e.type
        if t == pygame.QUIT:
            return Ev(t)
        if t == pygame.KEYDOWN:
            key = e.key
            if key == getattr(pygame, "K_AC_BACK", None):          # botão "voltar" do Android
                key = pygame.K_m if self.screen_id == SC_GAME else pygame.K_ESCAPE
            return Ev(t, key=key, unicode=getattr(e, "unicode", ""))
        if self.portrait:
            return None
        if t in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEBUTTONUP):
            if e.button != 1:
                return None
            kind = "down" if t == pygame.MOUSEBUTTONDOWN else "up"
            return self.pointer("mouse", kind, self.to_logical(e.pos))
        if t == pygame.MOUSEMOTION:
            return self.pointer("mouse", "move", self.to_logical(e.pos))
        fingers = {getattr(pygame, "FINGERDOWN", -1): "down", getattr(pygame, "FINGERUP", -2): "up",
                   getattr(pygame, "FINGERMOTION", -3): "move"}
        if t in fingers:
            ww, wh = self.window.get_size()
            return self.pointer("finger", fingers[t], self.to_logical((e.x * ww, e.y * wh)))
        if t == getattr(pygame, "MOUSEWHEEL", -4):
            return Ev(t, x=getattr(e, "x", 0), y=getattr(e, "y", 0))
        return None

    def pointer(self, src, kind, pos):
        """Um toque pode chegar como dedo E como mouse emulado: aqui vira um clique só."""
        now = time.monotonic()
        if kind == "down":
            last = self._last_down
            if (last is not None and last[0] != src and now - last[1] < 0.4
                    and abs(pos[0] - last[2][0]) < 80 and abs(pos[1] - last[2][1]) < 80):
                return None                              # cópia do mesmo toque, por outro caminho
            self._last_down = (src, now, pos)
            self._ptr_src = src
            return Ev(pygame.MOUSEBUTTONDOWN, button=1, pos=pos)
        if self._ptr_src != src:
            return None
        if kind == "up":
            self._ptr_src = None
            return Ev(pygame.MOUSEBUTTONUP, button=1, pos=pos)
        return Ev(pygame.MOUSEMOTION, pos=pos)

    def win_font(self, size):
        f = self._win_font.get(size)
        if f is None:
            f = self._win_font[size] = make_font(size, True)
        return f

    def present(self):
        """Mostra o quadro 1280x720 na janela, ajustado e centralizado (com barras)."""
        win = pygame.display.get_surface()
        if win is None:
            return
        self.window = win
        ww, wh = win.get_size()
        if ww < 2 or wh < 2:
            return
        self.portrait = wh > ww * 1.05
        if self.portrait:                                # celular em pé: pede para girar
            win.fill(FELT)
            size = max(18, ww // 14)
            font = self.win_font(size)
            for i, line in enumerate(("Gire o celular", "para o modo paisagem")):
                img = font.render(line, True, GOLD if i == 0 else WHITE)
                y = int(wh / 2 + (i - 0.5) * size * 1.5)
                win.blit(img, img.get_rect(center=(ww // 2, y)))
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


# ============================================================================
# Teclado na tela
# ============================================================================


class TecladoMixin:
    """Teclado na tela (modo toque)."""

    KB_ROW_H, KB_GAP, KB_PAD = 44, 5, 8

    def kb_rows(self):
        digits = [(c, c, 1) for c in "1234567890"]
        if self.focus == "chat":
            return [digits,
                    [(c, c, 1) for c in "QWERTYUIOP"],
                    [(c, c, 1) for c in "ASDFGHJKL"],
                    [("<shift>", "Maiúsc", 1.7)] + [(c, c, 1) for c in "ZXCVBNM"]
                    + [("<bs>", "Apagar", 1.7)],
                    [("<done>", "Fechar", 1.8), (",", ",", 1), (" ", "Espaço", 4), (".", ".", 1),
                     ("!", "!", 1), ("?", "?", 1), ("<send>", "Enviar", 2)]]
        if self.focus == "name":
            return [digits,
                    [(c, c, 1) for c in "QWERTYUIOP"],
                    [(c, c, 1) for c in "ASDFGHJKL"],
                    [("<shift>", "Maiúsc", 1.7)] + [(c, c, 1) for c in "ZXCVBNM"]
                    + [("<bs>", "Apagar", 1.7)],
                    [("-", "-", 1), ("_", "_", 1), (" ", "Espaço", 5), ("<done>", "Pronto", 2.4)]]
        return [digits, [(".", ".", 1), (":", ":", 1), ("<bs>", "Apagar", 3), ("<done>", "Pronto", 3)]]

    def kb_panel(self):
        n = len(self.kb_rows())
        h = 2 * self.KB_PAD + n * self.KB_ROW_H + (n - 1) * self.KB_GAP
        return pygame.Rect(40, 700 - h, W - 80, h)

    def kb_keys(self):
        """[(retângulo, símbolo, rótulo)] das teclas na tela."""
        panel = self.kb_panel()
        keys = []
        y = panel.y + self.KB_PAD
        inner_w = panel.w - 2 * self.KB_PAD
        for row in self.kb_rows():
            unit = (inner_w - self.KB_GAP * (len(row) - 1)) / float(sum(w for _, _, w in row))
            x = panel.x + self.KB_PAD
            for tok, label, w in row:
                keys.append((pygame.Rect(int(x), int(y), int(unit * w), self.KB_ROW_H), tok, label))
                x += unit * w + self.KB_GAP
            y += self.KB_ROW_H + self.KB_GAP
        return keys

    def kb_press(self, tok):
        k = self.focus
        if tok == "<send>":
            self.send_chat()
            return
        if tok == "<done>":
            self.kb_open = False
            if k == "chat":
                self.chat_typing = False
        elif tok == "<bs>":
            self.fields[k] = self.fields[k][:-1]
        elif tok == "<shift>":
            self.kb_shift = not self.kb_shift
        else:
            ch = tok
            if ch.isalpha():
                ch = ch.upper() if self.kb_shift else ch.lower()
            if field_accepts(k, ch) and len(self.fields[k]) < FIELD_LIMITS[k]:
                self.fields[k] += ch
                if ch.isalpha():
                    self.kb_shift = False
        if k == "name" and not self.fields[k]:
            self.kb_shift = True

    def draw_keyboard(self, s):
        panel = self.kb_panel()
        pygame.draw.rect(s, (6, 40, 28), panel, border_radius=14)
        pygame.draw.rect(s, GOLD, panel, width=2, border_radius=14)
        for rect, tok, label in self.kb_keys():
            if len(tok) == 1 and tok.isalpha():
                label = tok.upper() if self.kb_shift else tok.lower()
            color = (35, 80, 66)
            if tok == "<shift>":
                color = (200, 140, 30) if self.kb_shift else (60, 90, 80)
            elif tok == "<done>":
                color = (40, 150, 80)
            elif tok == "<bs>":
                color = (150, 60, 60)
            draw_button(s, rect, label, self.f_txt, color, True, None)


# ============================================================================
# Eventos das telas
# ============================================================================


class EventosMixin:
    """Tratamento de eventos de cada tela: menus, sliders, saguão e jogo."""

    def handle_event(self, e):
        if self.handle_chat_event(e):
            return
        if e.type == pygame.QUIT:
            self.quit()
            return
        if self.confirm_exit:
            self.ev_confirm(e)
            return
        sc = self.screen_id
        if sc == SC_MENU:
            self.ev_menu(e)
        elif sc == SC_SOLO:
            self.ev_solo(e)
        elif sc == SC_HOST:
            self.ev_host(e)
        elif sc == SC_JOIN:
            self.ev_join(e)
        elif sc == SC_LOBBY:
            self.ev_lobby(e)
        elif sc == SC_GAME:
            self.ev_game(e)

    def sliders_here(self):
        """Sliders da tela atual: {nome: (rect, mínimo, máximo)}."""
        if self.screen_id == SC_SOLO:
            return self.solo_sliders
        if self.screen_id == SC_LOBBY and self.mode == "host" and self.lobby is not None:
            return self.lobby_sliders
        return {}

    def slider_value_now(self, name):
        if self.screen_id == SC_SOLO:
            return self.num_players if name == "players" else self.num_cards
        lob = self.lobby
        return lob["target"] if name == "players" else lob["cards"]

    def slider_set(self, name, v):
        if self.screen_id == SC_SOLO:
            if name == "players":
                self.num_players = v
            else:
                self.num_cards = v
        elif self.slider_vals.get(name) != v:
            self.link.tx({"t": name, "n": v})           # no saguão quem decide é o servidor
        self.slider_vals[name] = v

    def handle_slider(self, e):
        """Arrastar sliders (mouse ou dedo). Devolve True se o evento foi consumido."""
        sliders = self.sliders_here()
        if e.type == pygame.MOUSEBUTTONDOWN and getattr(e, "button", 1) == 1:
            for name, (rect, lo, hi) in sliders.items():
                if rect.inflate(0, 24).collidepoint(e.pos):
                    self.slider_drag = name
                    self.slider_vals[name] = self.slider_value_now(name)
                    self.slider_set(name, slider_value(rect, e.pos[0], lo, hi))
                    return True
            return False
        if self.slider_drag is not None and self.slider_drag in sliders:
            if e.type == pygame.MOUSEMOTION:
                rect, lo, hi = sliders[self.slider_drag]
                self.slider_set(self.slider_drag, slider_value(rect, e.pos[0], lo, hi))
                return True
            if e.type == pygame.MOUSEBUTTONUP:
                self.slider_drag = None
                return True
        elif e.type == pygame.MOUSEBUTTONUP:
            self.slider_drag = None
        return False

    @staticmethod
    def _click(e):
        return e.type == pygame.MOUSEBUTTONDOWN and e.button == 1

    @staticmethod
    def _key(e):
        return e.key if e.type == pygame.KEYDOWN else None

    def ev_menu(self, e):
        key = self._key(e)
        if key == pygame.K_ESCAPE:
            self.quit()
        elif key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            self.goto(SC_SOLO)
        elif self._click(e):
            b = self.menu_btns
            if b["solo"].collidepoint(e.pos):
                self.goto(SC_SOLO)
            elif b["host"].collidepoint(e.pos):
                self.goto(SC_HOST)
            elif b["join"].collidepoint(e.pos):
                self.goto(SC_JOIN)
            elif b["quit"].collidepoint(e.pos):
                self.quit()

    def ev_solo(self, e):
        if self.handle_slider(e):
            return
        key = self._key(e)
        if key == pygame.K_ESCAPE:
            self.goto(SC_MENU)
        elif key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            self.start_solo()
        elif key in (pygame.K_LEFT, pygame.K_RIGHT):
            self.num_players = max(2, min(MAX_PLAYERS, self.num_players + (1 if key == pygame.K_RIGHT else -1)))
        elif key in (pygame.K_DOWN, pygame.K_UP):
            self.num_cards = max(MIN_CARDS, min(MAX_CARDS, self.num_cards + (1 if key == pygame.K_UP else -1)))
        elif self._click(e):
            for i, rect in self.menu_skill_btns:
                if rect.collidepoint(e.pos):
                    self.skill_idx = i
            if self.btn_start.collidepoint(e.pos):
                self.start_solo()
            elif self.btn_back.collidepoint(e.pos):
                self.goto(SC_MENU)

    def handle_text(self, e, order):
        """Edição dos campos de texto (teclado físico e teclado na tela).
        Devolve True se o evento foi consumido."""
        if self._click(e):
            if self.kb_open:
                for rect, tok, _label in self.kb_keys():
                    if rect.collidepoint(e.pos):
                        self.kb_press(tok)
                        return True
                if self.kb_panel().collidepoint(e.pos):
                    return True
            for k in order:
                if self.field_rects[k].collidepoint(e.pos):
                    self.focus = k
                    self.kb_open = True
                    self.kb_shift = (k == "name" and not self.fields[k])
            return False
        if e.type != pygame.KEYDOWN:
            return False
        k = self.focus
        if k not in order:
            k = self.focus = order[0]
        if e.key == pygame.K_TAB:
            self.focus = order[(order.index(k) + 1) % len(order)]
            return True
        if e.key == pygame.K_BACKSPACE:
            self.fields[k] = self.fields[k][:-1]
            return True
        ch = getattr(e, "unicode", "")
        if (isinstance(ch, str) and len(ch) == 1 and ch.isprintable()
                and field_accepts(k, ch) and len(self.fields[k]) < FIELD_LIMITS[k]):
            self.fields[k] += ch
            return True
        return False

    def ev_host(self, e):
        if self.handle_text(e, ("name", "port")):
            return
        key = self._key(e)
        if key == pygame.K_ESCAPE:
            self.goto(SC_MENU)
        elif key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            self.host_room()
        elif self._click(e):
            if self.btn_create.collidepoint(e.pos):
                self.host_room()
            elif self.btn_back_center.collidepoint(e.pos):
                self.goto(SC_MENU)

    def ev_join(self, e):
        if self.handle_text(e, ("name", "host", "port")):
            return
        key = self._key(e)
        if key == pygame.K_ESCAPE:
            self.drop_link()
            self.goto(SC_MENU)
        elif key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            self.join_room()
        elif self._click(e):
            if self.btn_connect.collidepoint(e.pos):
                self.join_room()
            elif self.btn_join_back.collidepoint(e.pos):
                self.drop_link()
                self.goto(SC_MENU)
            elif self.btn_search.collidepoint(e.pos):
                self.search_rooms()
            else:
                for room, rect in zip(self.found_rooms, self.room_rows):
                    if rect.collidepoint(e.pos):
                        self.fields["host"] = room["ip"]
                        self.fields["port"] = str(room["port"])

    def ev_lobby(self, e):
        key = self._key(e)
        lob = self.lobby
        if key == pygame.K_ESCAPE:
            self.leave_to_menu()
            return
        if lob is None:
            return
        is_host = self.mode == "host"
        if is_host and self.handle_slider(e):
            return
        if is_host and key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            self.link.tx({"t": "start"})
        elif self._click(e):
            if self.btn_lobby_leave.collidepoint(e.pos):
                self.leave_to_menu()
            elif is_host:
                if self.btn_lobby_start.collidepoint(e.pos):
                    self.link.tx({"t": "start"})
                elif self.btn_replace.collidepoint(e.pos):
                    self.link.tx({"t": "replace", "v": not self.lobby["replace"]})
                for i, rect in enumerate(self.lobby_skill_btns):
                    if rect.collidepoint(e.pos):
                        self.link.tx({"t": "skill", "idx": i})
                for i, row in enumerate(self.lobby_rows[:len(lob["players"])]):
                    if i > 0 and lob["players"][i]["kind"] == "human" \
                            and self.kick_rect(row).collidepoint(e.pos):
                        self.link.tx({"t": "kick", "seat": i})

    @staticmethod
    def kick_rect(row):
        return pygame.Rect(row.right - 56, row.y + 9, 44, 40)

    def ev_game(self, e):
        v = self.view
        if v is None:
            return
        phase = v["phase"]
        # Mão: arrastar para os lados rola; um toque rápido seleciona a carta.
        if e.type == pygame.MOUSEBUTTONDOWN:
            self.drag = None
        if (e.type == pygame.MOUSEBUTTONDOWN and e.button == 1 and phase != "over"
                and self.in_hand_zone(e.pos)):
            self.drag = {"x": e.pos[0], "scroll": self.hand_scroll, "moved": False}
            return
        if e.type == pygame.MOUSEMOTION and self.drag is not None:
            dx = e.pos[0] - self.drag["x"]
            if abs(dx) > 14:
                self.drag["moved"] = True
            if self.drag["moved"]:
                want = self.drag["scroll"] - dx
                self.hand_scroll = min(max(want, 0.0), self.hand_metrics()[2])
                if self.hand_scroll != want:              # bateu na ponta: reancora para voltar sem "folga"
                    self.drag["x"] = e.pos[0]
                    self.drag["scroll"] = self.hand_scroll
            return
        if e.type == pygame.MOUSEBUTTONUP and e.button == 1 and self.drag is not None:
            moved = self.drag["moved"]
            self.drag = None
            if not moved:
                if self.my_turn(v):
                    self.toggle_card_at(e.pos)
                elif phase == "reveal":
                    self.skip_reveal()
            return
        if e.type == getattr(pygame, "MOUSEWHEEL", -4):
            self.hand_scroll -= 90 * (getattr(e, "y", 0) or getattr(e, "x", 0))
            return
        click = self._click(e)
        key = self._key(e)
        if key == pygame.K_m or (click and phase != "over" and self.btn_exit.collidepoint(e.pos)):
            self.confirm_exit = True
            return
        enter = key in (pygame.K_RETURN, pygame.K_KP_ENTER)
        if self.my_turn(v):
            if key == pygame.K_ESCAPE or (click and self.selected
                                          and self.btn_clear.collidepoint(e.pos)):
                self.selected.clear()
            elif enter:
                self.human_play()
            elif click and self.btn_play.collidepoint(e.pos):
                self.human_play()
        elif phase == "challenge" and v["can_challenge"]:
            if key == pygame.K_d or (click and self.btn_call.collidepoint(e.pos)):
                self.link.tx({"t": "challenge"})
                v["can_challenge"] = False
            elif key in (pygame.K_SPACE, pygame.K_p) or (click and self.btn_pass.collidepoint(e.pos)):
                self.link.tx({"t": "pass"})
                v["can_challenge"] = False
                v["passed"] = True
        elif phase == "reveal":
            if click or enter or key == pygame.K_SPACE:
                self.skip_reveal()
        elif phase == "over":
            if enter or (click and self.btn_over_a.collidepoint(e.pos)):
                self.over_primary()
            elif click and self.btn_over_b.collidepoint(e.pos):
                self.leave_to_menu()

    def skip_reveal(self):
        if self.view_t > 0.5 and not self.skipped:
            self.link.tx({"t": "skip"})
            self.skipped = True

    def over_primary(self):
        if self.mode == "solo":
            self.start_solo()
        elif self.mode == "host":
            self.link.tx({"t": "rematch"})

    def ev_confirm(self, e):
        key = self._key(e)
        if key in (pygame.K_s, pygame.K_RETURN, pygame.K_KP_ENTER):
            self.leave_to_menu()
        elif key in (pygame.K_n, pygame.K_ESCAPE):
            self.confirm_exit = False
        elif self._click(e):
            if self.btn_yes.collidepoint(e.pos):
                self.leave_to_menu()
            elif self.btn_no.collidepoint(e.pos):
                self.confirm_exit = False

    def human_play(self):
        cards = [c for c in self.hand if c in self.selected]
        if not 1 <= len(cards) <= 4:
            return
        self.link.tx({"t": "play", "cards": [[c.rank, c.suit, c.deck] for c in cards]})
        self.selected.clear()

    def toggle_card_at(self, pos):
        idx = self.hit_test(pos)
        if idx is None:
            return
        card = self.hand[idx]
        if card in self.selected:
            self.selected.discard(card)
        elif len(self.selected) < 4:
            self.selected.add(card)


# ============================================================================
# Mão de cartas
# ============================================================================


class MaoMixin:
    """Posição das cartas da mão e rolagem por arrasto."""

    def hand_metrics(self):
        """(passo entre cartas, largura total, rolagem máxima). Com muitas cartas a mão
        passa da tela e se rola arrastando (passo mínimo maior no toque)."""
        n = len(self.hand)
        avail = W - 120
        if n <= 1:
            step = CARD_W + 10
        else:
            min_step = 40
            step = max(min_step, min(CARD_W + 10, (avail - CARD_W) / (n - 1)))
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


# ============================================================================
# Telas de menu
# ============================================================================


class TelaMenusMixin:
    """Desenho do menu, das configurações, da tela de entrada e do saguão."""

    def draw_notice(self, s, pos, anchor="midtop"):
        if self.notice:
            color = RED_BAD if self.notice_err else GOLD
            draw_text(s, self.notice, self.f_small, color, pos, anchor)

    def draw_title(self, s, text):
        draw_text(s, text, self.f_big, GOLD, (W // 2, 60), "midtop", shadow=True)

    def draw_main_menu(self, s):
        mouse = self.mouse_pos()
        draw_text(s, "LOROTA", self.f_title, GOLD, (W // 2, 60), "midtop", shadow=True)
        self.draw_notice(s, (W // 2, 214))
        b = self.menu_btns
        draw_button(s, b["solo"], "Jogar contra bots", self.f_med, (40, 150, 80), True, mouse)
        draw_button(s, b["host"], "Criar sala (LAN)", self.f_med, (35, 110, 150), True, mouse)
        draw_button(s, b["join"], "Entrar em sala (LAN)", self.f_med, (35, 110, 150), True, mouse)
        draw_button(s, b["quit"], "Sair", self.f_txt, (110, 60, 60), True, mouse)

    def draw_solo(self, s):
        mouse = self.mouse_pos()
        self.draw_title(s, "Contra bots")
        n, d = self.num_players, self.num_cards
        draw_text(s, f"Jogadores: {n}   (você + {n - 1} {'bot' if n == 2 else 'bots'})",
                  self.f_med, WHITE, (W // 2, 132), "midtop")
        rect, lo, hi = self.solo_sliders["players"]
        draw_slider(s, rect, n, lo, hi)
        draw_text(s, str(lo), self.f_small, DIM, (rect.x + 18, rect.bottom + 6), "midtop")
        draw_text(s, str(hi), self.f_small, DIM, (rect.right - 18, rect.bottom + 6), "midtop")
        draw_text(s, f"Cartas por jogador: {d}   ({n * d} cartas na mesa)",
                  self.f_med, WHITE, (W // 2, 232), "midtop")
        rect, lo, hi = self.solo_sliders["cards"]
        draw_slider(s, rect, d, lo, hi)
        draw_text(s, str(lo), self.f_small, DIM, (rect.x + 18, rect.bottom + 6), "midtop")
        draw_text(s, str(hi), self.f_small, DIM, (rect.right - 18, rect.bottom + 6), "midtop")
        draw_text(s, "Dificuldade dos bots", self.f_med, WHITE, (W // 2, 340), "midtop")
        for i, rect in self.menu_skill_btns:
            color = (200, 140, 30) if i == self.skill_idx else (30, 90, 70)
            draw_button(s, rect, SKILLS[i][0], self.f_txt, color, True, mouse)
        draw_button(s, self.btn_start, "JOGAR", self.f_big, (40, 150, 80), True, mouse)
        draw_button(s, self.btn_back, "Voltar", self.f_txt, (110, 60, 60), True, mouse)

    def draw_field(self, s, key, label):
        rect = self.field_rects[key]
        draw_text(s, label, self.f_small, DIM, (rect.x, rect.y - 26))
        focused = self.focus == key
        pygame.draw.rect(s, (8, 44, 30), rect, border_radius=10)
        pygame.draw.rect(s, GOLD if focused else (70, 140, 105), rect,
                         width=3 if focused else 2, border_radius=10)
        text = self.fields[key]
        font = self.fit_text(text + "|", rect.w - 28, [self.f_med, self.f_txt, self.f_small])
        if focused and int(time.monotonic() * 2) % 2 == 0:
            text += "|"
        draw_text(s, text, font, WHITE, (rect.x + 14, rect.centery), "midleft")

    def draw_host_setup(self, s):
        mouse = self.mouse_pos()
        self.draw_title(s, "Criar sala (LAN)")
        self.draw_field(s, "name", "Seu nome")
        self.draw_field(s, "port", "Porta da sala")
        self.draw_notice(s, (W // 2, 418))
        draw_button(s, self.btn_create, "CRIAR SALA", self.f_med, (40, 150, 80), True, mouse)
        draw_button(s, self.btn_back_center, "Voltar", self.f_txt, (110, 60, 60), True, mouse)
        hints = [
            "Todos precisam estar na mesma rede (Wi-Fi ou cabo).",
            "Se o Windows perguntar sobre o firewall, permita em \"Rede privada\".",
            "Toque nos campos para digitar.",
        ]
        for i, line in enumerate(hints):
            draw_text(s, line, self.f_small, DIM, (W // 2, 610 + i * 26), "midtop")
        if self.kb_open:
            self.draw_keyboard(s)

    def draw_join(self, s):
        mouse = self.mouse_pos()
        self.draw_title(s, "Entrar em sala (LAN)")
        self.draw_field(s, "name", "Seu nome")
        self.draw_field(s, "host", "IP do anfitrião (ex.: 192.168.0.12)")
        self.draw_field(s, "port", "Porta")
        self.draw_notice(s, (120, 424), "topleft")
        draw_button(s, self.btn_connect, "CONECTAR", self.f_med, (40, 150, 80), True, mouse)
        draw_button(s, self.btn_join_back, "Voltar", self.f_txt, (110, 60, 60), True, mouse)

        pygame.draw.rect(s, (10, 56, 38), self.rooms_box, border_radius=16)
        pygame.draw.rect(s, (60, 125, 92), self.rooms_box, width=2, border_radius=16)
        draw_text(s, "Salas encontradas na rede", self.f_small, GOLD,
                  (self.rooms_box.x + 16, self.rooms_box.y - 28))
        if not self.found_rooms:
            msg = "Procurando..." if self.searching else "Nenhuma sala encontrada. Digite o IP ao lado."
            draw_text(s, msg, self.f_small, DIM, self.rooms_box.center, "center")
        for room, rect in zip(self.found_rooms, self.room_rows):
            pygame.draw.rect(s, (22, 92, 66) if room["open"] else (40, 60, 52), rect, border_radius=10)
            selected = (self.fields["host"] == room["ip"]
                        and self.fields["port"] == str(room["port"]))
            pygame.draw.rect(s, GOLD if selected else (70, 140, 105), rect,
                             width=3 if selected else 1, border_radius=10)
            label = f"{room['room']}   {room['ip']}:{room['port']}"
            draw_text(s, label, self.f_txt, WHITE if room["open"] else DIM,
                      (rect.x + 14, rect.centery), "midleft")
            tag = f"{room['players']}/{room['max']}" + ("" if room["open"] else "  fechada")
            draw_text(s, tag, self.f_small, DIM, (rect.right - 14, rect.centery), "midright")
        label = "Procurando..." if self.searching else "Procurar de novo"
        draw_button(s, self.btn_search, label, self.f_txt, (35, 110, 150), not self.searching, mouse)
        if self.kb_open:
            self.draw_keyboard(s)

    def draw_lobby(self, s):
        mouse = self.mouse_pos()
        lob = self.lobby
        if lob is None:
            draw_text(s, "Entrando na sala...", self.f_big, WHITE, (W // 2, H // 2), "center")
            return
        is_host = self.mode == "host"
        self.draw_title(s, lob["room"])
        if is_host and lob["port"]:
            ips = lob["ips"] or ["127.0.0.1"]
            addr = "   ou   ".join(f"{ip}:{lob['port']}" for ip in ips[:2])
            draw_text(s, "Passe este endereço para os amigos:", self.f_small, DIM,
                      (W // 2, 118), "midtop")
            draw_text(s, addr, self.f_med, WHITE, (W // 2, 142), "midtop")
        elif not is_host:
            draw_text(s, "Você está na sala. Aguarde o anfitrião começar.", self.f_small, DIM,
                      (W // 2, 130), "midtop")
        players = lob["players"]
        tags = {"host": "anfitrião", "human": "jogador", "bot": "bot"}
        for i, row in enumerate(self.lobby_rows):
            if i >= len(players):
                pygame.draw.rect(s, (40, 100, 75), row, width=1, border_radius=14)
                continue
            pygame.draw.rect(s, (10, 56, 38), row, border_radius=14)
            p = players[i]
            pygame.draw.rect(s, GOLD if i == lob["you"] else (60, 125, 92), row,
                             width=3 if i == lob["you"] else 2, border_radius=14)
            name = p["name"] + ("  (você)" if i == lob["you"] else "")
            font = self.fit_text(name, 230, [self.f_txt, self.f_small])
            draw_text(s, name, font, WHITE, (row.x + 18, row.centery), "midleft")
            kickable = is_host and i > 0 and p["kind"] == "human"
            right = row.right - (68 if kickable else 18)
            draw_text(s, tags.get(p["kind"], ""), self.f_small, DIM, (right, row.centery), "midright")
            if kickable:
                draw_button(s, self.kick_rect(row), "x", self.f_med, (150, 50, 50), True, mouse)

        draw_button(s, self.btn_lobby_leave, "Sair", self.f_txt, (110, 60, 60), True, mouse)
        n, d = lob["target"], lob["cards"]
        if is_host:
            if self.slider_drag is None:
                self.slider_vals["players"], self.slider_vals["cards"] = n, d
            n = self.slider_vals.get("players", n)
            d = self.slider_vals.get("cards", d)
            draw_text(s, f"Jogadores: {n}", self.f_med, WHITE, (960, 178))
            rect, lo, hi = self.lobby_sliders["players"]
            draw_slider(s, rect, n, lo, hi)
            draw_text(s, f"Cartas por jogador: {d}", self.f_med, WHITE, (960, 258))
            rect, lo, hi = self.lobby_sliders["cards"]
            draw_slider(s, rect, d, lo, hi)
            draw_text(s, "Dificuldade dos bots", self.f_small, DIM, (960, 344))
            for i, rect in enumerate(self.lobby_skill_btns):
                color = (200, 140, 30) if i == lob["skill"] else (30, 90, 70)
                draw_button(s, rect, SKILLS[i][0], self.f_txt, color, True, mouse)
            draw_button(s, self.btn_replace,
                        "Quem sair: um bot assume" if lob["replace"] else "Quem sair: é eliminado",
                        self.f_small, (30, 90, 70) if lob["replace"] else (150, 90, 40), True, mouse)
            draw_button(s, self.btn_lobby_start, "INICIAR", self.f_big, (40, 150, 80),
                        len(players) >= 2, mouse)
            humans = sum(1 for p in players if p["kind"] != "bot")
            draw_text(s, f"{humans} humano{'' if humans == 1 else 's'}, {len(players) - humans} bot"
                      f"{'' if len(players) - humans == 1 else 's'}", self.f_small, DIM,
                      (1100, 556), "midtop")
        else:
            draw_text(s, f"Jogadores: {n}", self.f_med, WHITE, (960, 190))
            draw_text(s, f"Cartas por jogador: {d}", self.f_med, WHITE, (960, 236))
            draw_text(s, "Dificuldade: " + SKILLS[lob["skill"]][0], self.f_txt, DIM, (960, 288))
            draw_text(s, "Quem sair: " + ("um bot assume" if lob["replace"] else "é eliminado"),
                      self.f_txt, DIM, (960, 328))
            draw_text(s, "Aguardando o anfitrião iniciar a partida...", self.f_med, GOLD,
                      (960, 600))


# ============================================================================
# Tela da partida
# ============================================================================


PILE_OFFSETS = [(0, 0), (3, -2), (-2, 3), (2, 2), (-3, -1),
                (1, -3), (4, 1), (-1, 4), (3, 3), (-4, 2)]


class TelaJogoMixin:
    """Desenho da partida: oponentes, mesa, mão, botões e fim de jogo."""

    def draw_game(self, s):
        v = self.view
        if v is None:
            draw_text(s, "Carregando...", self.f_big, WHITE, (W // 2, H // 2), "center")
            return
        self.draw_opponents(s, v)
        self.draw_center(s, v)
        self.draw_log(s, v)
        self.draw_status(s, v)
        self.draw_hand(s, v)
        self.draw_game_buttons(s, v)
        if v["phase"] == "over":
            self.draw_game_over(s, v)

    def draw_opponents(self, s, v):
        n = len(v["players"])
        others = [(v["you"] + 1 + j) % n for j in range(n - 1)]
        k = len(others)
        if k > 4:                                     # 5+ oponentes: painéis compactos em 2 fileiras
            per_row = (k + 1) // 2
            left, right = 140, W - 20
            for r, row in enumerate((others[:per_row], others[per_row:])):
                slot = (right - left) / float(len(row))
                pw = int(min(210, slot - 10))
                for j, idx in enumerate(row):
                    cx = int(left + slot * (j + 0.5))
                    panel = pygame.Rect(0, 0, pw, 80)
                    panel.midtop = (cx, 10 + r * 88)
                    active = v["current"] == idx and v["phase"] != "over"
                    pygame.draw.rect(s, (10, 56, 38), panel, border_radius=14)
                    pygame.draw.rect(s, GOLD if active else (60, 125, 92), panel,
                                     width=4 if active else 2, border_radius=14)
                    name = self.pname(idx)
                    font = self.fit_text(name, pw - 18, [self.f_txt, self.f_small])
                    draw_text(s, name, font, WHITE, (cx, panel.y + 8), "midtop")
                    draw_text(s, "eliminado" if v["players"][idx].get("out") else cartas(v["players"][idx]["count"]), self.f_small, DIM,
                              (cx, panel.y + 36), "midtop")
                    if v["phase"] == "think" and v["current"] == idx:
                        dots = "." * (int((v["elapsed"] + self.view_t) * 3) % 4)
                        draw_text(s, "pensando" + dots, self.f_small, GOLD, (cx, panel.y + 56), "midtop")
            return
        for j, idx in enumerate(others):
            p = v["players"][idx]
            cx = int(W * (j + 1) / (k + 1))
            panel = pygame.Rect(0, 0, 230, 120)
            panel.midtop = (cx, 30)
            active = v["current"] == idx and v["phase"] != "over"
            pygame.draw.rect(s, (10, 56, 38), panel, border_radius=16)
            pygame.draw.rect(s, GOLD if active else (60, 125, 92), panel,
                             width=4 if active else 2, border_radius=16)
            name = self.pname(idx)
            font = self.fit_text(name, 206, [self.f_med, self.f_txt, self.f_small])
            draw_text(s, name, font, WHITE, (cx, 38), "midtop")
            draw_text(s, "eliminado" if p.get("out") else cartas(p["count"]), self.f_txt, DIM, (cx, 72), "midtop")
            m = min(p["count"], 8)
            if m:
                total = 34 + 14 * (m - 1)
                x0 = cx - total // 2
                for i in range(m):
                    s.blit(self.art.small_back, (x0 + 14 * i, 96))
            if v["phase"] == "think" and v["current"] == idx:
                dots = "." * (int((v["elapsed"] + self.view_t) * 3) % 4)
                draw_text(s, "pensando" + dots, self.f_small, GOLD, (cx, 154), "midtop")

    def draw_center(self, s, v):
        cx = W // 2
        top = 215
        last = v["last"]

        # pilha
        pile_n = v["pile"] - (last["n"] if last else 0)
        pile_x = cx - 280
        if pile_n > 0:
            for i in range(min(pile_n, 10)):
                ox, oy = PILE_OFFSETS[i]
                s.blit(self.art.back, (pile_x + ox, top + oy))
            label = f"Pilha: {pile_n}"
        else:
            pygame.draw.rect(s, (60, 130, 95), (pile_x, top, CARD_W, CARD_H),
                             width=2, border_radius=9)
            label = "Pilha vazia"
        draw_text(s, label, self.f_txt, WHITE, (pile_x + CARD_W // 2, top + CARD_H + 12), "midtop")

        # carta da vez
        rp = pygame.Rect(0, 0, 112, 150)
        rp.midtop = (cx + 260, top)
        draw_text(s, "Carta da vez", self.f_txt, DIM, (cx + 260, top - 30), "midtop")
        pygame.draw.rect(s, (250, 240, 190), rp, border_radius=16)
        pygame.draw.rect(s, GOLD, rp, width=4, border_radius=16)
        draw_text(s, RANK_NAMES[v["rank"]], self.f_rank_big, INK, rp.center, "center")
        draw_text(s, RANK_SG[v["rank"]], self.f_med, WHITE, (cx + 260, rp.bottom + 10), "midtop")

        # jogada atual (virada) ou cartas reveladas
        items = None
        res = v["result"]
        if v["phase"] == "challenge" and last:
            items = [None] * last["n"]
        elif v["phase"] == "reveal" and res:
            items = [Card(*c) for c in res["cards"]]
        if not items:
            return

        step = 52
        total = CARD_W + step * (len(items) - 1)
        x0 = cx - total // 2
        for i, card in enumerate(items):
            x = x0 + i * step
            if card is None:
                s.blit(self.art.back, (x, top))
            else:
                ok = card.rank == res["rank"] or card.rank == JOKER_RANK
                pygame.draw.rect(s, GREEN_OK if ok else RED_BAD,
                                 (x - 4, top - 4, CARD_W + 8, CARD_H + 8), border_radius=12)
                s.blit(self.art.face(card), (x, top))

        if v["phase"] == "challenge":
            draw_text(s, f"{self.pname(last['player'])}: {claim_text(last['n'], last['rank'])}",
                      self.f_med, WHITE, (cx, top + CARD_H + 12), "midtop")
            if v["can_challenge"]:
                frac = max(0.0, 1.0 - (v["elapsed"] + self.view_t) / v["window"])
                bar = pygame.Rect(cx - 150, top + CARD_H + 58, 300, 10)
                pygame.draw.rect(s, (8, 44, 30), bar, border_radius=5)
                if frac > 0:
                    pygame.draw.rect(s, GOLD, pygame.Rect(bar.x, bar.y, int(bar.w * frac), bar.h),
                                     border_radius=5)
        else:
            text, color = ("VERDADE!", GREEN_OK) if res["truthful"] else ("MENTIRA!", RED_BAD)
            draw_text(s, text, self.f_big, color, (cx, top + CARD_H + 8), "midtop", shadow=True)

    def draw_log(self, s, v):
        x, y = 40, 196
        draw_text(s, "Registro", self.f_small, GOLD, (x, y - 4))
        lines = v["log"][-7:]
        for i, line in enumerate(lines):
            newest = i == len(lines) - 1
            font = self.fit_text(line, 290, [self.f_log, self.f_small])
            draw_text(s, line, font, WHITE if newest else DIM, (x, y + 26 + i * 24))

    def draw_status(self, s, v):
        phase = v["phase"]
        text = ""
        if phase in ("turn", "think"):
            if self.my_turn(v):
                text = f"Sua vez! Escolha de 1 a 4 cartas e diga que são {RANK_PL[v['rank']]}."
            else:
                text = f"Vez de {self.pname(v['current'])}..."
        elif phase == "challenge":
            last = v["last"]
            who = self.pname(last["player"])
            empty = v["players"][last["player"]]["count"] == 0
            if last["player"] == v["you"]:
                text = ("Você jogou sua última carta! Esperando alguém duvidar..." if empty
                        else "Esperando alguém duvidar...")
            elif v["can_challenge"]:
                if empty:
                    text = f"{who} ficou sem cartas! Se ninguém duvidar, vence."
                else:
                    text = f"{who} jogou {claim_text(last['n'], last['rank'])}. Você duvida?"
            else:
                text = "Você deixou passar..."
        elif phase == "reveal":
            text = v["log"][-1] if v["log"] else ""
        if text:
            font = self.fit_text(text, W - 120, [self.f_med, self.f_txt])
            draw_text(s, text, font, WHITE, (W // 2, 440), "midtop", shadow=True)

    def draw_hand(self, s, v):
        mouse = self.mouse_pos()
        rects = self.hand_layout()
        my_turn = self.my_turn(v)
        hover = self.hit_test(mouse) if my_turn else None
        s.set_clip(pygame.Rect(24, H - CARD_H - 28 - 40, W - 48, CARD_H + 28 + 40))
        for i, (card, rect) in enumerate(zip(self.hand, rects)):
            r = rect
            if i == hover and card not in self.selected:
                r = rect.move(0, -10)
            if card in self.selected:
                pygame.draw.rect(s, GOLD, r.inflate(8, 8), border_radius=12)
            s.blit(self.art.face(card), r.topleft)
        s.set_clip(None)

        active = v["current"] == v["you"] and v["phase"] != "over"
        me = v["players"][v["you"]]["name"]
        label = "Você" if self.mode == "solo" else f"Você ({me})"
        font = self.fit_text(label, 300, [self.f_med, self.f_txt, self.f_small])
        draw_text(s, label, font, GOLD if active else WHITE, (44, 496))
        draw_text(s, cartas(len(self.hand)), self.f_txt, DIM, (44, 530))
        _, total, max_scroll = self.hand_metrics()
        if max_scroll > 0:
            draw_text(s, "Arraste a mão para os lados", self.f_small, GOLD, (44, 560))
            track = pygame.Rect(60, H - 26, W - 120, 5)
            pygame.draw.rect(s, (8, 44, 30), track, border_radius=3)
            thumb_w = max(40, int(track.w * (W - 120) / total))
            thumb_x = track.x + int((track.w - thumb_w) * (self.hand_scroll / max_scroll))
            pygame.draw.rect(s, GOLD, (thumb_x, track.y, thumb_w, track.h), border_radius=3)

    def draw_game_buttons(self, s, v):
        mouse = self.mouse_pos()
        phase = v["phase"]
        if phase != "over":
            draw_button(s, self.btn_exit, "Sair", self.f_small, (110, 60, 60), True, mouse)
        if self.my_turn(v):
            n = len(self.selected)
            draw_button(s, self.btn_play, f"JOGAR ({n})", self.f_med,
                        (40, 150, 80), 1 <= n <= 4, mouse)
            if n:
                draw_button(s, self.btn_clear, "Limpar", self.f_txt, (35, 100, 120), True, mouse)
        elif phase == "challenge" and v["can_challenge"]:
            draw_button(s, self.btn_call, "DUVIDO!", self.f_med,
                        (190, 45, 50), True, mouse)
            draw_button(s, self.btn_pass, "Deixar passar", self.f_txt, (40, 100, 120), True, mouse)
        elif phase == "reveal" and not self.skipped:
            msg = "Toque para continuar"
            draw_text(s, msg, self.f_small, DIM, (W - 60, 520), "topright")

    def draw_game_over(self, s, v):
        mouse = self.mouse_pos()
        s.blit(self.overlay, (0, 0))
        w = v["winner"]
        if w == v["you"]:
            draw_text(s, "VOCÊ VENCEU!", self.f_title, GOLD, (W // 2, 200), "midtop", shadow=True)
            sub = "Mandou bem no blefe!"
        else:
            name = self.pname(w)
            font = self.f_title if len(name) <= 10 else self.f_big
            draw_text(s, f"{name} venceu!", font, WHITE, (W // 2, 200), "midtop", shadow=True)
            sub = f"Você terminou com {cartas(len(self.hand))} na mão."
        draw_text(s, sub, self.f_med, DIM, (W // 2, 330), "midtop")
        if self.mode == "solo":
            draw_button(s, self.btn_over_a, "Jogar de novo", self.f_med, (40, 150, 80), True, mouse)
            draw_button(s, self.btn_over_b, "Menu", self.f_txt, (110, 60, 60), True, mouse)
        elif self.mode == "host":
            draw_button(s, self.btn_over_a, "Nova partida (voltar à sala)", self.f_txt,
                        (40, 150, 80), True, mouse)
            draw_button(s, self.btn_over_b, "Fechar a sala", self.f_txt, (110, 60, 60), True, mouse)
        else:
            draw_text(s, "Aguardando o anfitrião...", self.f_med, GOLD, (W // 2, 420), "midtop")
            draw_button(s, self.btn_over_b, "Sair", self.f_txt, (110, 60, 60), True, mouse)

    def draw_confirm(self, s):
        mouse = self.mouse_pos()
        s.blit(self.overlay, (0, 0))
        panel = pygame.Rect(W // 2 - 270, 250, 540, 230)
        pygame.draw.rect(s, (10, 56, 38), panel, border_radius=20)
        pygame.draw.rect(s, GOLD, panel, width=3, border_radius=20)
        if self.mode == "host":
            lines = ["Fechar a sala?", "Todos os jogadores serão desconectados."]
        elif self.mode == "client":
            lines = ["Sair da partida?", "Um bot vai assumir as suas cartas."]
        else:
            lines = ["Abandonar a partida?", ""]
        if self.screen_id == SC_LOBBY:
            lines[1] = ""
        draw_text(s, lines[0], self.f_big, WHITE, (W // 2, 278), "midtop")
        draw_text(s, lines[1], self.f_small, DIM, (W // 2, 340), "midtop")
        draw_button(s, self.btn_yes, "Sair", self.f_txt,
                    (150, 50, 50), True, mouse)
        draw_button(s, self.btn_no, "Continuar", self.f_txt,
                    (40, 110, 80), True, mouse)


# ============================================================================
# Aplicativo e laço principal
# ============================================================================


class App(SessaoMixin, ChatMixin, JanelaMixin, TecladoMixin, EventosMixin, MaoMixin, TelaMenusMixin, TelaJogoMixin):
    """Aplicativo do jogo."""

    def __init__(self):
        pygame.init()
        pygame.display.set_caption("Lorota")
        self.mobile = True
        self.touch = True
        self.window = self.open_window()
        self.canvas = pygame.Surface((W, H))
        self.screen = self.canvas         # o jogo desenha em 1280x720 e depois é ajustado à janela
        self.view_rect = pygame.Rect(0, 0, W, H)
        self.view_scale = 1.0
        self.fast_scale = False
        self._scale_ms = 0.0
        self._win_font = {}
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

        # toque / mão / teclado na tela
        self.hand_scroll = 0.0
        self.drag = None
        self.kb_open = False
        self.kb_shift = False
        self.portrait = False
        self._ptr_src = None
        self._last_down = None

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
        self.kb_open = False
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
            self.draw_chat_keyboard(s)
        if self.confirm_exit:
            self.draw_confirm(s)

    def run(self):
        fps = MOBILE_FPS
        while self.running:
            dt = min(self.clock.tick(fps) / 1000.0, 0.1)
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


if __name__ == "__main__":
    main()
