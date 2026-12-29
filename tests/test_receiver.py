import os
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ubuntu"))
from relay import Receiver, PORT, receive, send, match_code
from devices import Keyboard


class FakeDesktop:
    def __init__(self):
        self.events = []
        self.code = None
        self.resets = 0
        self.ticket = threading.Event()
        self.ticket.set()
        self.audio_ok = True
        self.pointer_ok = True
        self.data = []
        self.held = set()

    def request_pair(self, address, code):
        self.code = code
        return self.ticket

    def connected(self, address):
        self.events.append("connected")

    def reset(self):
        self.resets += 1
        self.held.clear()

    def keyboard(self, on):
        self.events.append(("keyboard", on))

    def trackpad(self, on):
        self.events.append(("trackpad", on))

    def point(self, action, x, y):
        self.events.append((action, x, y))

    def mic(self, on):
        self.events.append(("mic", on))

    def key(self, code, down):
        if down:
            self.held.add(code)
        else:
            self.held.discard(code)
        self.events.append((code, down))

    def audio(self, pcm):
        self.data.append(pcm)


class TestRelay(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.desktop = FakeDesktop()
        self.r = Receiver(self.temp.name, self.desktop, "127.0.0.1")
        self.server = threading.Thread(target=self.r.run, daemon=True)
        self.server.start()

    def tearDown(self):
        self.r.stop()
        self.server.join(5)
        self.assertFalse(self.server.is_alive())
        self.temp.cleanup()

    def client(self):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.load_verify_locations(cafile=self.temp.name + "/cert.pem")
        s = ctx.wrap_socket(socket.create_connection(("127.0.0.1", PORT), timeout=4),
                            server_hostname="DeskRelay")
        self.addCleanup(s.close)
        return s

    def pair(self):
        s = self.client()
        send(s, b"N" + bytes(32))
        self.assertEqual(receive(s, 1), b"C")
        self.assertEqual(self.desktop.code, match_code(s.getpeercert(True), bytes(32)))
        send(s, b"Y")
        token = receive(s, 1)
        self.assertEqual(token[:1], b"T")
        send(s, b"S")
        self.assertEqual(receive(s, 1), b"O")
        return s, token[1:]

    def test_approval_required(self):
        self.desktop.ticket.clear()
        s = self.client()
        send(s, b"N" + bytes(32))
        self.assertEqual(receive(s, 1), b"C")
        send(s, b"Y")
        with self.assertRaises(TimeoutError):
            receive(s, .3)
        self.assertFalse(self.r.peer.exists())
        self.assertFalse(self.desktop.events)

    def test_reconnect(self):
        s, token = self.pair()
        s.close()
        for wrong in [b"R" + bytes(32), b"N" + token]:
            s = self.client()
            send(s, wrong)
            self.assertEqual(receive(s, 1), b"X")
            s.close()
        s = self.client()
        send(s, b"R" + token)
        self.assertEqual(receive(s, 1), b"O")
        for packet in [b"K1", b"E\x1e\x01", b"M1", b"A\x01\x02", b"K0", b"M0", b"P"]:
            send(s, packet)
        self.assertEqual(receive(s, 1), b"P")
        self.assertEqual(self.desktop.data, [b"\x01\x02"])
        self.assertIn((30, 1), self.desktop.events)

    def test_timeout_releases_keys(self):
        s, _ = self.pair()
        for msg in [b"K1", b"E\x1d\x01", b"P"]:
            send(s, msg)
        self.assertEqual(receive(s, 1), b"P")
        self.assertTrue(self.desktop.held)
        with self.assertRaises(EOFError):
            receive(s, 3)
        time.sleep(.05)
        self.assertFalse(self.desktop.held)

    def test_ignore_input_unless_enabled(self):
        s, _ = self.pair()
        send(s, b"E\x1e\x01")
        with self.assertRaises(EOFError):
            receive(s, 1)
        self.assertEqual(self.desktop.events, ["connected"])

    def test_audio_failure_keeps_keyboard(self):
        s, _ = self.pair()
        self.desktop.audio_ok = False
        send(s, b"P")
        self.assertEqual(receive(s, 1), b"B")
        self.assertEqual(receive(s, 1), b"P")
        for msg in [b"K1", b"E\x1e\x01", b"P"]:
            send(s, msg)
        self.assertEqual(receive(s, 1), b"P")
        self.assertIn((30, 1), self.desktop.events)

    def test_reject_pointer_without_authorization(self):
        s, token = self.pair()
        s.close()
        self.desktop.pointer_ok = False
        s = self.client()
        send(s, b"r" + token)
        self.assertEqual(receive(s, 1), b"O")
        send(s, b"T1")
        with self.assertRaises(EOFError):
            receive(s, 1)
        self.assertNotIn(("trackpad", True), self.desktop.events)

    def test_button_release(self):
        from unittest.mock import MagicMock
        keys = Keyboard.__new__(Keyboard)
        keys.buttons = set()
        keys.bus = MagicMock()
        keys.v = lambda signature, args: args
        keys.path, keys.iface, keys.dest, keys.session = ("/", "unused", "local", "/a")
        keys.pointer, keys.closed = True, False
        keys.point("button", 272, 1)
        keys.point("button", 272, 1)
        keys.release_pointer()
        self.assertFalse(keys.buttons)
        self.assertEqual([call.args[4][2:] for call in keys.bus.call.call_args_list],
                         [(272, 1), (272, 0)])

    def test_oversized_frame(self):
        s, _ = self.pair()
        s.sendall(b"\xff\xff")
        with self.assertRaises(EOFError):
            receive(s, 1)

    def test_keyboard_release(self):
        keys = Keyboard.__new__(Keyboard)
        keys.held = {29, 30, 42}
        calls = []
        keys.key = lambda key, down: calls.append((key, down))
        keys.release()
        self.assertEqual(sorted(calls), [(29, 0), (30, 0), (42, 0)])

    @unittest.skipUnless(os.environ.get("TEST_SWIFT"), "Run scripts/test.sh on macOS")
    def test_mac_interop(self):
        for attempt in [1, 2]:
            result = subprocess.run(["build/test-client"], timeout=10, text=True,
                env=dict(os.environ, TEST_PEER=self.temp.name + "/sender.json"),
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            print(result.stdout)
            self.assertEqual(result.returncode, 0)
            if attempt == 1:
                self.assertIn("PAIR " + self.desktop.code, result.stdout)
            self.assertEqual(self.desktop.data, [bytes([42]) * 960] * 100 * attempt)
            self.assertEqual(self.desktop.events.count((30, 1)), 100 * attempt)
            self.assertEqual(self.desktop.events.count((30, 0)), 100 * attempt)
            for packet in [("button", 272, 1), ("button", 272, 0), ("scroll", 0, -9),
                           ("trackpad", True), ("trackpad", False)]:
                self.assertEqual(self.desktop.events.count(packet), attempt)
            self.assertEqual(self.desktop.events.count(("move", -14, 320)), 100 * attempt)


if __name__ == "__main__":
    unittest.main(verbosity=2)
