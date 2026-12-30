"""DeskRelay wire protocol and single-peer TLS receiver. No desktop dependencies."""
import hashlib
import ipaddress
import select
import secrets
import socket
import ssl
import struct
import subprocess
import threading
import time
from pathlib import Path

from devices import Playback

PORT = 48521
MAX_PACKET = 8193


def send(sock, data):
    sock.sendall(struct.pack("!H", len(data)) + data)


def receive(sock, timeout):
    deadline = time.monotonic() + timeout

    def read(n):
        data = bytearray()
        while len(data) < n:
            left = deadline - time.monotonic()
            if left <= 0:
                raise TimeoutError()
            sock.settimeout(left)
            chunk = sock.recv(n - len(data))
            if not chunk:
                raise EOFError()
            data.extend(chunk)
        return bytes(data)

    size, = struct.unpack("!H", read(2))
    if not 1 <= size <= MAX_PACKET:
        raise ValueError("Invalid packet size")
    return read(size)


def save(path, data):
    temp = path.with_suffix(".new")
    temp.write_bytes(data)
    temp.chmod(0o600)
    temp.replace(path)


def identity(folder):
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder.chmod(0o700)
    cert, key = folder / "cert.pem", folder / "key.pem"
    if not (cert.exists() and key.exists()):
        subprocess.run(["openssl", "req", "-x509", "-newkey", "ec",
                        "-pkeyopt", "ec_paramgen_curve:prime256v1",
                        "-nodes", "-days", "3650", "-subj", "/CN=DeskRelay",
                        "-keyout", str(key), "-out", str(cert)],
                       check=True, capture_output=True)
        key.chmod(0o600)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.load_cert_chain(cert, key)
    return ctx, ssl.PEM_cert_to_DER_cert(cert.read_text())


def match_code(der, nonce):
    raw = hashlib.sha256(der + nonce).hexdigest()[:16].upper()
    return " ".join(raw[i:i+4] for i in range(0, 16, 4))


class Receiver:
    def __init__(self, folder, desktop, bind=""):
        self.desktop = desktop
        self.ctx, self.der = identity(Path(folder))
        self.peer = Path(folder) / "peer"
        self.stopped = threading.Event()
        self.active = None
        self.lock = threading.Lock()
        self.server = socket.socket()
        self.server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.server.bind((bind, PORT))
        self.server.listen(3)
        self.server.settimeout(0.5)

    def reject(self):
        with self.lock:
            if self.active:
                try:
                    self.active.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

    def stop(self, forget=False):
        self.stopped.set()
        with self.lock:
            if self.active:
                try:
                    self.active.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
            if forget:
                self.peer.unlink(missing_ok=True)
        self.server.close()

    def run(self):
        while not self.stopped.is_set():
            try:
                client, addr = self.server.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            with client:
                if not ipaddress.ip_address(addr[0]).is_private:
                    continue
                client.settimeout(4)
                client.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                try:
                    with self.ctx.wrap_socket(client, server_side=True) as sock:
                        with self.lock:
                            if self.stopped.is_set():
                                return
                            self.active = sock
                        self.session(sock, addr[0])
                except (OSError, EOFError, ValueError):
                    pass
                finally:
                    with self.lock:
                        self.active = None
                    self.desktop.reset()

    def session(self, sock, address):
        hello = receive(sock, 4)
        if len(hello) != 33:
            return
        extended = hello[:1] in (b"n", b"r", b"v", b"w")
        supports_playback = hello[:1] in (b"v", b"w")
        if supports_playback:
            hello = (b"N" if hello[0] == 118 else b"R") + hello[1:]
        elif extended:
            hello = hello[:1].upper() + hello[1:]
        if self.peer.exists():
            if hello[:1] != b"R" or not secrets.compare_digest(
                    hashlib.sha256(hello[1:]).digest(), self.peer.read_bytes()):
                send(sock, b"X")
                return
        elif hello[:1] == b"N":
            code = match_code(self.der, hello[1:])
            approved = self.desktop.request_pair(address, code)
            send(sock, b"C")
            if receive(sock, 60) != b"Y":
                return
            until = time.monotonic() + 60
            while not approved.wait(0.2):
                if self.stopped.is_set() or time.monotonic() >= until or select.select([sock], [], [], 0)[0]:
                    return
            token = secrets.token_bytes(32)
            send(sock, b"T" + token)
            if receive(sock, 5) != b"S":
                return
            with self.lock:
                if self.stopped.is_set():
                    return
                save(self.peer, hashlib.sha256(token).digest())
        else:
            send(sock, b"X")
            return
        # Report audio capability independently. A failed sound server must
        # never leave the sender claiming that an unusable mic is live.
        audio_ok = self.desktop.audio_ok
        pointer_ok = extended and self.desktop.pointer_ok
        send(sock, (b"O" if audio_ok else b"B") + (b"T" if pointer_ok else b"")
             + (b"S" if supports_playback else b""))
        self.desktop.connected(address)
        if supports_playback:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 8192)
        playback = Playback()
        try:
            self.relay(sock, audio_ok, pointer_ok, supports_playback, playback)
        finally:
            playback.close()

    def relay(self, sock, audio_ok, pointer_ok, supports_playback, playback):
        keyboard = mic = pointer = False
        deadline = time.monotonic() + 1.8
        while not self.stopped.is_set():
            left = deadline - time.monotonic()
            if left <= 0:
                raise TimeoutError()
            inputs = [sock]
            if playback.capture:
                inputs.append(playback.capture.stdout)
            ready = [sock] if sock.pending() else select.select(inputs, [], [], left)[0]
            if not ready:
                raise TimeoutError()
            if sock not in ready:
                try:
                    pcm = playback.packet()
                except (EOFError, OSError):
                    playback.close()
                    self.desktop.playback(False)
                    sock.settimeout(.2)
                    send(sock, b"SF")
                    continue
                if pcm:
                    # If the connection is stalled, close it rather than retaining stale audio.
                    sock.settimeout(.1)
                    send(sock, b"H" + pcm)
                continue
            msg = receive(sock, left)
            deadline = time.monotonic() + 1.8
            if audio_ok and not self.desktop.audio_ok:
                send(sock, b"B")
                audio_ok = False
            if msg == b"P":
                send(sock, b"P")
            elif supports_playback and msg in (b"S0", b"S1"):
                if msg == b"S1" and not playback.capture:
                    try:
                        playback.start()
                    except (OSError, ValueError, subprocess.SubprocessError):
                        send(sock, b"SF")
                    else:
                        self.desktop.playback(True)
                        send(sock, b"S1")
                elif msg == b"S0":
                    playback.close()
                    self.desktop.playback(False)
                deadline = time.monotonic() + 1.8
            elif msg in (b"K0", b"K1"):
                keyboard = msg == b"K1"
                self.desktop.keyboard(keyboard)
            elif pointer_ok and msg in (b"T0", b"T1"):
                pointer = msg == b"T1"
                self.desktop.trackpad(pointer)
            elif pointer and len(msg) == 5 and msg[:1] in (b"D", b"W"):
                dx, dy = struct.unpack("!hh", msg[1:])
                self.desktop.point("move" if msg[0] == 68 else "scroll", dx, dy)
            elif pointer and len(msg) == 3 and msg[0] == 76 and msg[1] <= 2 and msg[2] <= 1:
                self.desktop.point("button", 272 + msg[1], msg[2])
            elif msg in (b"M0", b"M1"):
                mic = msg == b"M1"
                self.desktop.mic(mic)
            elif keyboard and len(msg) == 3 and msg[0] == 69 and 0 < msg[1] <= 127 and msg[2] <= 1:
                self.desktop.key(msg[1], msg[2])
            elif mic and msg[:1] == b"A" and len(msg) >= 3 and len(msg) % 2 == 1:
                self.desktop.audio(msg[1:])
            else:
                raise ValueError("Unexpected input")
