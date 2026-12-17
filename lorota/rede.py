"""Rede: conexões TCP, cliente, ligação local do anfitrião e descoberta de salas por UDP."""

import collections
import json
import queue
import socket
import threading
import time

from .constantes import (
    DISCOVERY_PING, DISCOVERY_PORT, HEARTBEAT, MAX_LINE,
    MAX_PLAYERS, NET_TIMEOUT, PROTOCOL, ROOM_MAX)
from .textos import clean_name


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
