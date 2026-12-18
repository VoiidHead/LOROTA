"""Ligação do App com a rede: partida solo, criar/entrar em sala e mensagens recebidas."""

import threading

from .constantes import CHAT_KEEP, SC_GAME, SC_LOBBY, SC_MENU
from .textos import clean_name
from .regras import Card
from .rede import LocalLink, RemoteClient, discover_rooms
from .validacao import valid_chat, valid_lobby, valid_state
from .servidor import LorotaServer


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
