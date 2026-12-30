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
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ubuntu"))
from relay import Receiver, PORT, receive, send, match_code
from devices import Keyboard, Playback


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

    def playback(self, on):
        self.events.append(("playback", on))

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

    def test_stereo_playback_with_heartbeat_and_key(self):
        s, token = self.pair()
        s.close()
        s = self.client()
        send(s, b"w" + token)
        self.assertEqual(receive(s, 1), b"OTS")
        fd, writer = os.pipe()
        block = b"\x18\x00\xe0\xff" * 480
        closed = threading.Event()
        from types import SimpleNamespace
        def start(playback):
            playback.capture = SimpleNamespace(stdout=os.fdopen(fd, "rb", buffering=0))
        def close(playback):
            if playback.capture:
                playback.capture.stdout.close()
                playback.capture = None
                closed.set()
        try:
            with patch.object(Playback, "start", start), patch.object(Playback, "close", close):
                send(s, b"S1")
                self.assertEqual(receive(s, 1), b"S1")
                os.write(writer, block)
                send(s, b"K1")
                send(s, b"E\x1e\x01")
                send(s, b"P")
                self.assertEqual({receive(s, 1), receive(s, 1)}, {b"H" + block, b"P"})
                self.assertIn((30, 1), self.desktop.events)
                s.close()
                self.assertTrue(closed.wait(2))
        finally:
            os.close(writer)
            if not closed.is_set():
                os.close(fd)

    @unittest.skipUnless(os.environ.get("TEST_SWIFT"), "Run scripts/test.sh on macOS")
    def test_swift_reconnect_after_receiver_restart(self):
        process = subprocess.Popen(["build/test-client"], text=True,
            env=dict(os.environ, TEST_PEER=self.temp.name + "/sender.json", TEST_RECONNECT="1"),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.addCleanup(process.stdout.close)
        try:
            until = time.monotonic() + 5
            while "connected" not in self.desktop.events:
                self.assertLess(time.monotonic(), until)
                time.sleep(.02)
            self.r.stop()
            self.server.join(3)
            time.sleep(1.3)    # Keep the receiver unavailable through at least one retry.
            self.r = Receiver(self.temp.name, self.desktop, "127.0.0.1")
            self.server = threading.Thread(target=self.r.run, daemon=True)
            self.server.start()
            output, _ = process.communicate(timeout=14)
            self.assertEqual(process.returncode, 0, output)
            self.assertEqual(self.desktop.events.count("connected"), 2, output)
            self.assertEqual(output.count("PAIR "), 1, output)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(2)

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
