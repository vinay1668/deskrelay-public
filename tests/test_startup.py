"""Cold-start the receiver in a fresh GTK process, before any portal, sound or network access.

Run with a graphical session (or xvfb-run) and both Gdk 3 and Gdk 4 installed.
Usage: python3 tests/test_startup.py [extracted-package/usr/lib/deskrelay]
"""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = Path(sys.argv.pop(1)).resolve() if len(sys.argv) > 1 else ROOT / "ubuntu"
# Import the app FIRST. Loading Gtk in the harness first can hide Gdk version conflicts.
PROBE = """
import sys
from unittest.mock import patch
sys.path.insert(0, sys.argv.pop())
import deskrelay as app
assert app.Gtk.get_major_version() == 3
assert app.gi.get_required_version("Gdk") == "3.0"
def inspect(window):
    assert window.get_visible()
    print("receiver visible", flush=True)
    window.close()
with patch.object(app.Window, "start", inspect):
    instance = app.Gtk.Application()
    instance.connect("activate", app.activate)
    instance.run([])
"""


class Startup(unittest.TestCase):
    def check_window(self, command):
        with tempfile.TemporaryDirectory() as temp:
            stub = Path(temp) / "hostname"
            stub.write_text("#!/bin/sh\n" + command + "\n")
            stub.chmod(0o700)
            env = dict(os.environ, PATH=temp + os.pathsep + os.environ["PATH"])
            result = subprocess.run([sys.executable, "-I", "-c", PROBE, str(SOURCE)],
                                    text=True, capture_output=True, env=env, timeout=12)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("receiver visible", result.stdout, result.stderr)

    def test_initial_launch(self):
        self.check_window("echo 192.168.1.10")

    def test_failed_address_lookup(self):
        self.check_window("exit 1")

    def test_non_address_output(self):
        self.check_window("echo 'not-an-ip 192.168.1.10'")


if __name__ == "__main__":
    unittest.main(verbosity=2)
