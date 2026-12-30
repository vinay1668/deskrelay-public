"""GNOME keyboard and pointer portal and a temporary PulseAudio/PipeWire input."""
import json
import os
import tempfile
import secrets
import subprocess
import time


class Keyboard:
    def __init__(self, ready, error, revoked=None, restore_token=None):
        from gi.repository import Gio, GLib
        self.gio, self.v = Gio, GLib.Variant
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.dest = "org.freedesktop.portal.Desktop"
        self.path = "/org/freedesktop/portal/desktop"
        self.iface = "org.freedesktop.portal.RemoteDesktop"
        self.ready, self.error = ready, error
        self.on_revoked = revoked or error
        self.restore_token = restore_token
        self.session = None
        self.held = set()
        self.buttons = set()
        self.pointer = False
        self.closed = False

    def start(self):
        self.request("CreateSession", "(a{sv})", (), {
            "session_handle_token": self.v("s", "desk" + secrets.token_hex(8))
        }, self.select)

    def request(self, method, signature, args, options, next_step):
        token = "desk" + secrets.token_hex(8)
        options["handle_token"] = self.v("s", token)
        sender = self.bus.get_unique_name()[1:].replace(".", "_")
        path = self.path + "/request/" + sender + "/" + token

        def result(bus, name, obj, iface, signal, params):
            bus.signal_unsubscribe(sub)
            if self.closed:
                return
            status, values = params.unpack()
            if status:
                self.error("Keyboard access declined. Restart to allow it.")
                return
            try:
                next_step(values)
            except Exception as exc:
                self.error(str(exc))

        sub = self.bus.signal_subscribe(self.dest, "org.freedesktop.portal.Request",
                                        "Response", path, None, 0, result)
        self.bus.call_sync(self.dest, self.path, self.iface, method,
                           self.v(signature, args + (options,)), None, 0, 5000, None)

    def select(self, values):
        self.session = values["session_handle"]
        self.bus.signal_subscribe(self.dest, "org.freedesktop.portal.Session", "Closed",
                                  self.session, None, 0, self.revoked)
        options = {"types": self.v("u", 3)}
        version = self.bus.call_sync(self.dest, self.path, "org.freedesktop.DBus.Properties",
            "Get", self.v("(ss)", (self.iface, "version")), None, 0, 1500, None).unpack()[0]
        if version >= 2:
            options["persist_mode"] = self.v("u", 1)
            if self.restore_token:
                options["restore_token"] = self.v("s", self.restore_token)
        self.request("SelectDevices", "(oa{sv})", (self.session,), options, self.begin)

    def begin(self, _):
        self.request("Start", "(osa{sv})", (self.session, ""), {}, self.started)

    def started(self, values):
        self.restore_token = values.get("restore_token")
        self.pointer = bool(values.get("devices", 0) & 2)
        if values.get("devices", 0) & 1:
            self.ready()
        else:
            self.error("Keyboard access was not granted.")

    def revoked(self, *_):
        if not self.closed:
            self.closed = True
            self.held.clear()
            self.buttons.clear()
            self.on_revoked("Ubuntu stopped keyboard and pointer sharing.")

    def key(self, code, down):
        if self.closed or bool(down) == (code in self.held):
            return
        if down:
            self.held.add(code)
        else:
            self.held.discard(code)
        self.bus.call(self.dest, self.path, self.iface, "NotifyKeyboardKeycode",
                      self.v("(oa{sv}iu)", (self.session, {}, code, down)), None,
                      0, 1500, None, self.sent)

    def point(self, action, x, y):
        if self.closed or not self.pointer:
            return
        options = {}
        signature = "(oa{sv}dd)"
        if action == "button":
            if bool(y) == (x in self.buttons):
                return
            if y:
                self.buttons.add(x)
            else:
                self.buttons.discard(x)
            method = "NotifyPointerButton"
            signature = "(oa{sv}iu)"
        elif action == "scroll":
            method = "NotifyPointerAxis"
            if not x and not y:
                options["finish"] = self.v("b", True)
        else:
            method = "NotifyPointerMotion"
        self.bus.call(self.dest, self.path, self.iface, method,
                      self.v(signature, (self.session, options, x, y)), None,
                      0, 1500, None, self.sent)

    def release_pointer(self):
        for button in tuple(self.buttons):
            self.point("button", button, 0)

    def sent(self, bus, result):
        try:
            bus.call_finish(result)
        except Exception as exc:
            if not self.closed:
                self.close()
                self.on_revoked("Ubuntu input is unavailable. " + str(exc))

    def release(self):
        for code in tuple(self.held):
            self.key(code, 0)

    def close(self):
        if self.closed:
            return
        self.release_pointer()
        self.release()
        self.closed = True
        if self.session:
            try:
                self.bus.call_sync(self.dest, self.session, "org.freedesktop.portal.Session",
                                   "Close", None, None, 0, 1500, None)
            except Exception:
                pass


def pactl(*args):
    return subprocess.check_output(["pactl", *args], stderr=subprocess.PIPE,
                                   text=True, timeout=3).strip()


class Microphone:
    """Write PCM directly to a private pipe and meter the named input independently."""
    name = "deskrelay_mic"

    def __init__(self):
        self.modules = []
        self.player = self.probe = self.directory = self.fd = None
        self.original = None
        self.level = self.last = self.return_level = self.return_last = 0
        self.enabled = False
        self.warn = ""

    @staticmethod
    def peak(pcm):
        return max(map(abs, memoryview(pcm).cast("h")), default=0) / 32768

    def setup(self):
        # Let the audio server create the FIFO inside a directory accessible only
        # to this user. PulseAudio refuses a pre-existing FIFO.
        if os.getenv("DESKRELAY_COMPAT_AUDIO") == "1" or "pipewire" not in pactl("info").lower():
            self.compatibility()
            return
        self.directory = tempfile.TemporaryDirectory(prefix="deskrelay-",
                                                     dir=os.getenv("XDG_RUNTIME_DIR"))
        path = self.directory.name + "/audio"
        try:
            self.modules.append(pactl("load-module", "module-pipe-source",
                "file=" + path, "source_name=" + self.name, "format=s16le",
                "rate=48000", "channels=1", "channel_map=mono",
                "source_properties=device.description=DeskRelay_Mic"))
            for attempt in range(25):
                try:
                    self.fd = os.open(path, os.O_WRONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
                    break
                except OSError:
                    if attempt == 24:
                        raise
                    time.sleep(.02)
        except (OSError, subprocess.SubprocessError):
            self.close()
            self.compatibility()

    def compatibility(self):
        # Older servers lacking module-pipe-source can use a monitor instead.
        self.modules.append(pactl("load-module", "module-null-sink",
            "sink_name=deskrelay_bus", "channels=1", "channel_map=mono", "rate=48000",
            "sink_properties=device.description=DeskRelay_Bus"))
        self.modules.append(pactl("load-module", "module-remap-source",
            "source_name=" + self.name, "master=deskrelay_bus.monitor",
            "channels=1", "channel_map=mono", "master_channel_map=mono",
            "source_properties=device.description=DeskRelay_Mic"))
        pactl("set-sink-mute", "deskrelay_bus", "0")
        pactl("set-sink-volume", "deskrelay_bus", "100%")
        self.player = subprocess.Popen([
            "pacat", "--playback", "--raw", "--device=deskrelay_bus",
            "--format=s16le", "--rate=48000", "--channels=1", "--latency-msec=30",
            "--process-time-msec=5", "--client-name=DeskRelay"
        ], stdin=subprocess.PIPE, bufsize=0)
        os.set_blocking(self.player.stdin.fileno(), False)

    def enable(self):
        if self.enabled:
            return
        self.enabled = True
        self.warn = ""
        try:
            current = pactl("get-default-source")
            if current and current != self.name:
                pactl("set-default-source", self.name)
                self.original = current
        except (OSError, subprocess.SubprocessError):
            self.warn = "Select DeskRelay_Mic in Ubuntu Sound settings."
        try:
            # Only our virtual source is adjusted. Never modify hardware gain.
            pactl("set-source-volume", self.name, "100%")
            pactl("set-source-mute", self.name, "0")
            self.probe = subprocess.Popen([
                "parec", "--raw", "--device=" + self.name, "--format=s16le",
                "--rate=48000", "--channels=1", "--latency-msec=30",
                "--client-name=DeskRelayMeter"
            ], stdout=subprocess.PIPE, bufsize=0)
            os.set_blocking(self.probe.stdout.fileno(), False)
        except (OSError, subprocess.SubprocessError):
            self.warn = "Cannot verify Ubuntu input. Check DeskRelay_Mic in Sound settings."

    def poll_level(self):
        if not self.probe:
            return
        if self.probe.poll() is not None:
            self.warn = "Input meter unavailable. Check DeskRelay_Mic in Sound settings."
            return
        data = self.probe.stdout.read(65536)
        if data and len(data) >= 2:
            self.return_level = self.peak(data[:len(data) & ~1])
            self.return_last = time.monotonic()

    def write(self, pcm):
        now = time.monotonic()
        if now - self.last >= 0.04:
            self.level, self.last = self.peak(pcm), now
        try:
            if self.fd is not None:
                os.write(self.fd, pcm)
            elif self.player is not None and self.player.poll() is None:
                self.player.stdin.write(pcm)
            else:
                raise OSError("Audio server stopped")
        except BlockingIOError:
            pass  # A stalled source must not delay pointer or keyboard events.

    @staticmethod
    def stop_process(process, pipe):
        process.terminate()
        pipe.close()
        try:
            process.wait(timeout=.5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()

    def disable(self):
        self.enabled = False
        if self.probe:
            self.stop_process(self.probe, self.probe.stdout)
            self.probe = None
        if self.original:
            try:
                if pactl("get-default-source") == self.name:
                    pactl("set-default-source", self.original)
            except (OSError, subprocess.SubprocessError):
                pass
            self.original = None
        self.level = self.last = self.return_level = self.return_last = 0

    def streams(self):
        result = []
        for stream in json.loads(pactl("--format=json", "list", "source-outputs")):
            props = stream.get("properties", {})
            name = props.get("application.name") or props.get("application.process.binary")
            if name and name != "DeskRelayMeter" and not props.get("media.role") == "filter":
                result.append((int(stream["index"]), str(name)))
        return result

    def route(self, index, name):
        if not self.enabled or (index, name) not in self.streams():
            raise ValueError("That app stopped listening.")
        pactl("move-source-output", str(index), self.name)

    def close(self):
        self.disable()
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None
        if self.player:
            self.stop_process(self.player, self.player.stdin)
            self.player = None
        while self.modules:
            try:
                pactl("unload-module", self.modules.pop())
            except (OSError, subprocess.SubprocessError):
                pass
        if self.directory:
            self.directory.cleanup()
            self.directory = None


class Playback:
    """Route Ubuntu desktop output to a temporary stereo sink."""
    name = "deskrelay_playback"

    def __init__(self):
        self.module = self.previous = self.capture = None
        self.moved = []
        self.tail = b""

    def start(self):
        self.previous = pactl("get-default-sink")
        self.module = pactl("load-module", "module-null-sink",
                            f"sink_name={self.name}", "channels=2",
                            "channel_map=front-left,front-right", "rate=48000",
                            "sink_properties=device.description=DeskRelay_to_Mac")
        try:
            self.capture = subprocess.Popen([
                "parec", "--raw", f"--device={self.name}.monitor", "--format=s16le",
                "--rate=48000", "--channels=2", "--latency-msec=20",
                "--process-time-msec=10", "--client-name=DeskRelayPlayback"
            ], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
            os.set_blocking(self.capture.stdout.fileno(), False)
            sinks = {entry["name"]: entry["index"] for entry in
                     json.loads(pactl("--format=json", "list", "sinks"))}
            previous = sinks.get(self.previous)
            streams = json.loads(pactl("--format=json", "list", "sink-inputs"))
            pactl("set-default-sink", self.name)
            for stream in streams:
                if previous is not None and stream.get("sink") == previous:
                    index = str(stream["index"])
                    try:
                        pactl("move-sink-input", index, self.name)
                    except subprocess.CalledProcessError:
                        continue  # The application may have closed this stream.
                    self.moved.append(index)
        except (OSError, ValueError, subprocess.SubprocessError):
            self.close()
            raise

    def packet(self):
        data = self.capture.stdout.read(1920)
        if data is None:
            return b""
        if not data:
            raise EOFError("Playback source disappeared")
        data = self.tail + data
        end = len(data) - len(data) % 4
        self.tail = data[end:]
        return data[:end]

    def close(self):
        if self.module:
            # Keep a newer choice made by the user while streaming.
            try:
                if self.previous and pactl("get-default-sink") == self.name:
                    pactl("set-default-sink", self.previous)
            except (OSError, subprocess.SubprocessError):
                pass
            try:
                sinks = json.loads(pactl("--format=json", "list", "sinks"))
                relay_sink = next((sink["index"] for sink in sinks if sink["name"] == self.name), None)
                for stream in json.loads(pactl("--format=json", "list", "sink-inputs")):
                    index = str(stream["index"])
                    if index in self.moved and stream.get("sink") == relay_sink:
                        try:
                            pactl("move-sink-input", index, self.previous)
                        except subprocess.CalledProcessError:
                            pass
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
            self.moved.clear()
            try:
                pactl("unload-module", self.module)
            except (OSError, subprocess.SubprocessError):
                pass
            self.module = self.previous = None
        if self.capture:
            Microphone.stop_process(self.capture, self.capture.stdout)
            self.capture = None
        self.tail = b""
