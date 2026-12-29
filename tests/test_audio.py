"""Use an actual FIFO with a stand-in for the Ubuntu audio server."""
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ubuntu"))
import devices


class Routing(unittest.TestCase):
    def setUp(self):
        self.default = "deskrelay_mic"
        self.calls = []
        self.reader = None
        self.mic = devices.Microphone()
        self.addCleanup(self.close)

    def close(self):
        if self.reader is not None:
            os.close(self.reader)

    def command(self, *args):
        self.calls.append(args)
        if args[0] == "info":
            return "PulseAudio (on PipeWire)"
        if args[0] == "get-default-source":
            return self.default
        if args[0] == "set-default-source":
            self.default = args[1]
        if args[0] == "load-module":
            if args[1] == "module-pipe-source":
                path = next(arg[5:] for arg in args if arg.startswith("file="))
                os.mkfifo(path, 0o600)
                self.reader = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
            return "12"
        if args[:3] == ("list", "short", "sources"):
            return "51\tdeskrelay_mic\tPipeWire\ts16le 1ch 48000Hz\tRUNNING"
        return ""

    def exercise(self, new_default=None):
        tone = b"\x00\x18\x00\xe8" * 240
        # Simulate a silent monitor path. pacat accepts samples but its sink is muted.
        player = MagicMock()
        player.poll.return_value = None
        player.stdin.write.return_value = len(tone)
        with patch.object(devices, "pactl", self.command), patch.object(
                devices.subprocess, "Popen", return_value=player), patch.object(
                devices.os, "set_blocking"):
            self.mic.setup()
            try:
                if hasattr(self.mic, "enable"):
                    self.mic.enable()
                self.mic.write(tone)
                self.assertGreater(self.mic.level, 0)
                signal = (os.read(self.reader, len(tone)) if self.reader is not None
                          and self.default == "deskrelay_mic" else b"")
                self.assertTrue(any(signal), "Virtual mic silent while receiver meter moves")
                self.assertEqual(signal, tone)
                if new_default:
                    self.default = new_default
            finally:
                self.mic.close()

    def test_selected_source_avoids_silent_monitor(self):
        self.exercise()

    def test_default_input_and_restore(self):
        self.default = "webcam"
        self.exercise()
        self.assertEqual(self.default, "webcam")

    def test_preserve_user_choice(self):
        self.default = "webcam"
        self.exercise("headphones")
        self.assertEqual(self.default, "headphones")

if __name__ == "__main__":
    unittest.main(verbosity=2)
