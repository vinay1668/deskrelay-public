#!/usr/bin/python3
import os
import signal
import subprocess
import threading
import time
from pathlib import Path

import gi
gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk
from devices import Keyboard, Microphone
from relay import Receiver

STYLE = b"""
window {background: #101921; color: #edf5fa;}
#brand {color:#71e6c4; font-weight: bold; letter-spacing: 2px; font-size: 12px;}
#title {font-size: 25px; font-weight: bold;}
#detail {color:#afc1d0; font-size: 14px;}
#address {font-size: 18px; font-family: monospace; color: #82e7ce;}
#panel {background: #1b2934; border-radius: 13px; padding: 18px;}
#state {color:#82e7ce; font-weight:bold;}
button {background:#253a48; color:#e0eff8; border:0; border-radius:8px; padding:8px; box-shadow:none; text-shadow:none;}
button:hover {background:#38515e;}
button#yes {background:#76e5bd; color:#0e2421; font-weight:bold;}
levelbar trough {background:#2c414d; border:0;}
levelbar block.filled {background:#76e5bd; border:0;}
"""


def label(text, name="detail"):
    widget = Gtk.Label(label=text, xalign=0)
    widget.set_name(name)
    widget.set_line_wrap(True)
    widget.set_max_width_chars(46)
    widget.set_selectable(name == "address")
    return widget


def button(text, action):
    item = Gtk.Button(label=text)
    item.connect("clicked", lambda _: action())
    return item


def addresses():
    import ipaddress
    try:
        result = subprocess.check_output(["hostname", "-I"], text=True,
                                         errors="replace", timeout=2).split()
    except (OSError, subprocess.SubprocessError):
        return "Check your IP in Ubuntu Network settings"
    private = []
    for value in result:
        try:
            address = ipaddress.IPv4Address(value)
        except ValueError:
            continue
        if address.is_private and not address.is_loopback:
            private.append(str(address))
    return "   ".join(private) or "No local IPv4 address"


class Window(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="DeskRelay")
        self.set_default_size(436, 390)
        self.set_border_width(25)
        self.set_icon_name("deskrelay")
        self.connect("delete-event", self.exit)
        self.folder = Path(GLib.get_user_config_dir()) / "deskrelay"
        self.audio_device = Microphone()
        self.keys = self.receiver = self.approval = None
        self.restore_token = None
        self.restoring = False
        self.stopping = False
        self.audio_ok = False
        self.live = False
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        self.add(root)
        root.add(label("DESKRELAY    /    UBUNTU", "brand"))
        self.heading = label("Allow keyboard and pointer", "title")
        root.add(self.heading)
        self.detail = label("Approve the Ubuntu input prompt to start.")
        root.add(self.detail)
        self.address = label(addresses(), "address")
        root.add(self.address)
        self.pair = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.pair.set_name("panel")
        self.code = label("", "address")
        self.pair.add(self.code)
        accept = button("Codes match", self.approve)
        accept.set_name("yes")
        self.pair.add(accept)
        self.pair.add(button("Reject", self.reject))
        root.add(self.pair)
        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        panel.set_name("panel")
        root.add(panel)
        self.keyboard_state = self.row(panel, "Keyboard")
        self.pointer_state = self.row(panel, "Trackpad")
        self.mic_state = self.row(panel, "Microphone")
        self.playback_state = self.row(panel, "Ubuntu audio")
        panel.add(label("From Mac"))
        self.meter = Gtk.LevelBar()
        panel.add(self.meter)
        panel.add(label("Ubuntu input · DeskRelay_Mic"))
        self.return_meter = Gtk.LevelBar()
        panel.add(self.return_meter)
        self.route_button = button("Choose listening app…", self.choose_app)
        self.route_button.set_sensitive(False)
        root.add(self.route_button)
        self.note = label("Turn on the mic before starting dictation.")
        root.add(self.note)
        controls = Gtk.Box(spacing=8)
        self.restore = button("Restore input access", self.restore_input)
        root.add(self.restore)
        self.forget = button("Forget Mac", self.confirm_forget)
        controls.pack_start(self.forget, True, True, 0)
        controls.pack_start(button("Stop and quit", self.close), True, True, 0)
        root.pack_end(controls, False, False, 0)
        self.show_all()
        self.pair.hide()
        self.restore.hide()
        self.forget.set_sensitive(False)
        GLib.timeout_add(60, self.update_meter)
        GLib.idle_add(self.start)

    def row(self, panel, title):
        row = Gtk.Box(spacing=20)
        row.add(label(title))
        state = label("Off", "state")
        row.pack_end(state, False, False, 0)
        panel.add(row)
        return state

    def start(self):
        if self.stopping:
            return
        try:
            self.keys = Keyboard(self.listen, self.permission_failed,
                                 self.input_revoked, self.restore_token)
            self.keys.start()
        except Exception as exc:
            self.permission_failed(str(exc))

    def permission_failed(self, message):
        self.restoring = False
        self.restore_token = None
        if self.keys:
            self.keys.close()
        self.heading.set_text("Ubuntu input permission needed")
        self.detail.set_text(message)
        self.restore.show()

    def restore_input(self):
        if self.stopping or self.restoring:
            return
        self.restoring = True
        self.restore.hide()
        self.heading.set_text("Restoring input access")
        self.detail.set_text("Approve keyboard and pointer access if Ubuntu asks.")
        self.start()

    def input_revoked(self, message):
        if self.stopping:
            return
        if self.receiver:
            self.receiver.stop()
            self.receiver = None
        self.audio_ok = False
        self.audio_device.close()
        self.heading.set_text("Ubuntu paused input sharing")
        self.detail.set_text(message)
        self.playback_state.set_text("Local only")
        self.keyboard_state.set_text("Local only")
        self.pointer_state.set_text("Local only")
        self.mic_state.set_text("Off")
        self.route_button.set_sensitive(False)
        self.live = False
        self.forget.set_sensitive(False)
        self.restore.show()
        if self.restore_token:
            GLib.timeout_add(1200, self.restore_input)

    def choose_app(self):
        try:
            streams = self.audio_device.streams()
        except (OSError, ValueError, subprocess.SubprocessError):
            self.note.set_text("Cannot list recording apps. Check Ubuntu Sound settings.")
            return
        if not streams:
            self.note.set_text("Start dictation in the app first, then try again.")
            return
        menu = Gtk.Menu()
        self.stream_menu = menu
        for index, name in streams:
            entry = Gtk.MenuItem(label=f"{name}  ·  {index}")
            entry.connect("activate", self.select_app, index, name)
            menu.append(entry)
        menu.show_all()
        menu.popup_at_widget(self.route_button, Gdk.Gravity.SOUTH_WEST, Gdk.Gravity.NORTH_WEST, None)

    def select_app(self, _, index, name):
        try:
            self.audio_device.route(index, name)
            self.note.set_text(f"{name} is using DeskRelay_Mic.")
        except (OSError, ValueError, subprocess.SubprocessError):
            self.note.set_text("Could not switch the input. Restart dictation and try again.")

    def listen(self):
        self.restoring = False
        self.restore_token = self.keys.restore_token
        self.restore.hide()
        self.pointer_ok = self.keys.pointer
        try:
            self.receiver = Receiver(self.folder, self)
        except Exception as exc:
            self.fail("Cannot start receiver. " + str(exc))
            return
        try:
            self.audio_device.setup()
            self.audio_ok = True
        except (OSError, subprocess.SubprocessError):
            self.audio_device.close()
            self.audio_failed()
        self.waiting()
        threading.Thread(target=self.receiver.run, daemon=True).start()

    def audio_failed(self):
        self.audio_ok = False
        self.live = False
        self.route_button.set_sensitive(False)
        self.audio_device.disable()
        self.mic_state.set_text("Unavailable")
        self.note.set_text("Audio unavailable. Check PipeWire or PulseAudio and restart DeskRelay.")

    def waiting(self):
        if self.stopping or self.receiver is None:
            return
        self.approval = None
        self.pair.hide()
        self.keys.release()
        self.set_keyboard(False)
        self.set_trackpad(False)
        self.set_mic(False)
        self.playback_state.set_text("Local only")
        self.heading.set_text("Waiting for Mac")
        self.detail.set_text("Enter this IP address in the DeskRelay menu on your Mac.")
        self.forget.set_sensitive(self.receiver.peer.exists())

    def request_pair(self, address, code):
        ticket = threading.Event()
        GLib.idle_add(self.show_pair, address, code, ticket)
        return ticket

    def show_pair(self, address, code, ticket):
        if self.stopping:
            return
        self.approval = ticket
        self.heading.set_text("Check the pairing code")
        self.detail.set_text(f"Only approve {address} if all four groups match on your Mac.")
        self.code.set_text(code)
        self.pair.show_all()

    def approve(self):
        if self.approval:
            self.approval.set()
            self.pair.hide()
            self.heading.set_text("Confirm on your Mac")

    def reject(self):
        if self.receiver:
            self.receiver.reject()
        self.pair.hide()

    def connected(self, address):
        GLib.idle_add(self.show_connected, address)

    def show_connected(self, address):
        if self.stopping:
            return
        self.pair.hide()
        self.heading.set_text("Mac connected")
        self.detail.set_text(f"{address}  ·  F6 keys   F7 mic   F8 pad   F9 all")
        self.forget.set_sensitive(True)

    def keyboard(self, on):
        GLib.idle_add(self.set_keyboard, on)

    def set_keyboard(self, on):
        if not on:
            self.keys.release()
        self.keyboard_state.set_text("From Mac" if on else "Local only")

    def trackpad(self, on):
        GLib.idle_add(self.set_trackpad, on)

    def set_trackpad(self, on):
        if not on:
            self.keys.release_pointer()
        self.pointer_state.set_text(("From Mac" if on else "Local only")
                                    if self.pointer_ok else "Not granted")

    def point(self, action, x, y):
        GLib.idle_add(self.keys.point, action, x, y)

    def key(self, code, down):
        GLib.idle_add(self.keys.key, code, down)

    def playback(self, on):
        GLib.idle_add(self.playback_state.set_text, "To Mac" if on else "Local only")

    def mic(self, on):
        GLib.idle_add(self.set_mic, on)

    def set_mic(self, on):
        if self.stopping:
            return
        self.live = on and self.audio_ok
        self.route_button.set_sensitive(self.live)
        if self.live:
            self.audio_device.enable()
            self.note.set_text(self.audio_device.warn or
                "If dictation is empty, start listening and choose the app above.")
        else:
            self.audio_device.disable()
            if self.audio_ok:
                self.note.set_text("Turn on the mic before starting dictation.")
        if self.audio_ok:
            self.mic_state.set_text("Live" if on else "Off")

    def audio(self, pcm):
        if self.audio_ok:
            try:
                self.audio_device.write(pcm)
            except (OSError, ValueError):
                self.audio_ok = False
                GLib.idle_add(self.audio_failed)

    def update_meter(self):
        active = self.live and time.monotonic() - self.audio_device.last < 0.3
        if self.live:
            self.audio_device.poll_level()
            if self.audio_device.warn and self.note.get_text() != self.audio_device.warn:
                self.note.set_text(self.audio_device.warn)
        returned = self.live and time.monotonic() - self.audio_device.return_last < .35
        self.return_meter.set_value(self.audio_device.return_level ** .5 if returned else 0)
        if self.audio_ok and self.audio_device.player and self.audio_device.player.poll() is not None:
            self.audio_failed()
        self.meter.set_value(self.audio_device.level ** 0.5 if active else 0)
        return not self.stopping

    def reset(self):
        GLib.idle_add(self.waiting)

    def confirm_forget(self):
        dialog = Gtk.MessageDialog(transient_for=self, modal=True,
            message_type=Gtk.MessageType.QUESTION, buttons=Gtk.ButtonsType.OK_CANCEL,
            text="Disconnect, forget the Mac and close DeskRelay?")
        result = dialog.run()
        dialog.destroy()
        if result == Gtk.ResponseType.OK:
            self.shutdown(True)
            self.close()

    def fail(self, message):
        self.shutdown()
        self.heading.set_text("Receiver stopped")
        self.detail.set_text(message)
        self.pair.hide()
        self.forget.set_sensitive(False)
        self.keyboard_state.set_text("Off")
        self.pointer_state.set_text("Off")
        self.mic_state.set_text("Off")

    def shutdown(self, forget=False):
        if self.stopping:
            return
        self.stopping = True
        if self.receiver:
            self.receiver.stop(forget)
        if self.keys:
            self.keys.close()
        self.audio_ok = False
        self.audio_device.close()

    def exit(self, *_):
        self.shutdown()
        return False


def activate(app):
    if app.get_active_window():
        app.get_active_window().present()
        return
    css = Gtk.CssProvider()
    css.load_from_data(STYLE)
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css, 800)
    Window(app)


if __name__ == "__main__":
    os.umask(0o077)
    app = Gtk.Application(application_id="io.deskrelay.Receiver", flags=Gio.ApplicationFlags.FLAGS_NONE)
    app.connect("activate", activate)
    def quit_app():
        for window in app.get_windows():
            window.close()
        return False
    for sig in (signal.SIGINT, signal.SIGTERM):
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, quit_app)
    app.run()
