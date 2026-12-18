"""Regras do jogo e inteligência dos bots (não dependem de pygame nem de rede)."""

import random
from collections import namedtuple

from .constantes import DECK_SIZE, JOKER_RANK, JOKER_SUITS, MAX_CARDS, MAX_DECKS, MIN_CARDS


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
