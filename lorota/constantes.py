"""Constantes do jogo: tamanho da tela, cartas, cores, limites de rede e telas."""


W, H = 1280, 720


FPS = 60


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
