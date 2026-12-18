"""Servidor da partida: sala de espera, assentos, regras aplicadas e chat. É a única fonte da verdade."""

import json
import os
import queue
import random
import socket
import threading
import time

from .constantes import (
    CHAT_COOLDOWN, CHAT_MAX, DEFAULT_CARDS, DEFAULT_PORT, DEFAULT_TARGET,
    DISCOVERY_PING, DISCOVERY_PORT, HEARTBEAT, MAX_CARDS, MIN_CARDS,
    MAX_PLAYERS, NET_TIMEOUT, PROTOCOL, RANK_SG,
    ROOM_MAX, SKILLS, valid_card_values)
from .textos import cartas, claim_text, clean_name
from .regras import Card, Game, bot_pick_cards, bot_wants_challenge
from .rede import ServerConn, local_ips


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
