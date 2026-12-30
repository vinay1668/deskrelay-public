"""Isolated PulseAudio integration test. Only a synthetic signal and virtual devices."""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ubuntu"))
from devices import Microphone, Playback, pactl


def test_mic():
    mic = Microphone()
    capture = None
    try:
        mic.setup()
        mic.enable()
        assert pactl("get-default-source") == mic.name
        capture = subprocess.Popen(["parec", "--raw", "--client-name=TestDictation",
                                    "--device=test_sink.monitor",
                                    "--rate=48000", "--format=s16le", "--channels=1",
                                    "--latency-msec=30"], stdout=subprocess.PIPE, bufsize=0)
        os.set_blocking(capture.stdout.fileno(), False)
        # A repeating test waveform, 10 ms per block.
        block = (b"\x00\x10" * 24 + b"\x00\xf0" * 24) * 10
        peak = 0
        captured = bytearray()
        for i in range(140):
            mic.write(block)
            time.sleep(.01)
            mic.poll_level()
            peak = max(peak, mic.return_level)
            captured.extend(capture.stdout.read(65536) or b"")
            if i == 40:
                assert not any(captured), "Simulated app should start on a silent input"
                apps = mic.streams()
                assert len(apps) == 1 and apps[0][1] == "TestDictation", apps
                mic.route(*apps[0])
        print("Virtual mic peak", peak, "recording bytes", len(captured))
        assert peak > 0.08 and block[:96] in captured
    finally:
        if capture:
            capture.terminate()
            capture.wait(2)
            capture.stdout.close()
        mic.close()
    assert mic.name not in pactl("list", "short", "sources")


def test_playback():
    playback = Playback()
    stream = subprocess.Popen(["pacat", "--raw", "--playback", "--channels=2",
                               "--rate=48000", "--format=s16le", "--latency-msec=20",
                               "--client-name=TestPlayer"], stdin=subprocess.PIPE, bufsize=0)
    sample = b"\x00\x18\x00\xe8"
    try:
        time.sleep(.15)
        playback.start()
        assert pactl("get-default-sink") == playback.name
        os.set_blocking(stream.stdin.fileno(), False)
        recorded = bytearray()
        for _ in range(150):
            try:
                stream.stdin.write(sample * 480)
            except BlockingIOError:
                pass
            time.sleep(.01)
            recorded.extend(playback.packet())
        assert sample * 10 in recorded, "Existing player did not reach the stereo monitor"
    finally:
        playback.close()
        stream.terminate()
        stream.wait(2)
        stream.stdin.close()
    assert pactl("get-default-sink") == "test_sink"
    assert playback.name not in pactl("list", "short", "sinks")
    print("Stereo playback forwarded and the previous output restored")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        os.chmod(tmp, 0o700)
        os.environ.update(HOME=tmp, XDG_RUNTIME_DIR=tmp, PULSE_RUNTIME_PATH=tmp,
                          PULSE_STATE_PATH=tmp, PULSE_CONFIG_PATH=tmp,
                          PULSE_SERVER="unix:" + tmp + "/native")
        args = ["pulseaudio", "-n", "--daemonize=no", "--exit-idle-time=-1",
                "--use-pid-file=no", "--disable-shm=yes", "--realtime=no",
                "-L", "module-native-protocol-unix socket=" + tmp + "/native",
                "-L", "module-null-sink sink_name=test_sink"]
        if os.environ.get("PA_HOME"):
            args += ["-p", os.environ["PA_HOME"] + "/lib/pulseaudio/modules"]
        server = subprocess.Popen(args)
        try:
            for _ in range(100):
                if server.poll() is not None:
                    raise RuntimeError("Isolated sound server failed")
                if Path(tmp, "native").exists():
                    break
                time.sleep(.03)
            test_mic()
            test_playback()
        finally:
            server.terminate()
            server.wait(4)
