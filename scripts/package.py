"""Create an architecture-independent Debian archive with no install scripts."""
from pathlib import Path
import io
import tarfile

CONTROL = """Package: deskrelay
Version: 0.2.0
Section: utils
Priority: optional
Architecture: all
Maintainer: DeskRelay <deskrelay@localhost>
Depends: python3 (>= 3.10), python3-gi, gir1.2-gtk-3.0, pulseaudio-utils, openssl, xdg-desktop-portal, xdg-desktop-portal-gnome
Description: Receive keyboard input and microphone audio from your paired Mac
 Uses the desktop portal and PulseAudio or PipeWire. Runs as your user.
"""
DESKTOP = """[Desktop Entry]
Type=Application
Name=DeskRelay
Comment=Receive keyboard and microphone from a Mac
Exec=/usr/bin/python3 -I /usr/lib/deskrelay/launch.py
Icon=deskrelay
Terminal=false
Categories=Utility;
StartupNotify=true
"""
LAUNCHER = """import sys, runpy
sys.path.insert(0, '/usr/lib/deskrelay')
runpy.run_module('deskrelay', run_name='__main__')
"""


def archive(files):
    result = io.BytesIO()
    with tarfile.open(fileobj=result, mode="w:xz", format=tarfile.GNU_FORMAT) as tar:
        dirs = {str(d) for name in files for d in Path(name).parents if str(d) != "."}
        for d in sorted(dirs):
            info = tarfile.TarInfo("./" + d + "/")
            info.type = tarfile.DIRTYPE
            info.mode = 0o755
            info.uname = info.gname = "root"
            tar.addfile(info)
        for name, content in files.items():
            info = tarfile.TarInfo("./" + name)
            info.size = len(content)
            info.mode = 0o644
            info.uname = info.gname = "root"
            tar.addfile(info, io.BytesIO(content))
    return result.getvalue()


files = {"usr/lib/deskrelay/" + p.name: p.read_bytes() for p in Path("ubuntu").glob("*.py")}
files["usr/lib/deskrelay/launch.py"] = LAUNCHER.encode()
files["usr/share/applications/io.deskrelay.Receiver.desktop"] = DESKTOP.encode()
files["usr/share/icons/hicolor/256x256/apps/deskrelay.png"] = Path("build/DeskRelay.iconset/icon_256x256.png").read_bytes()
with open("build/deskrelay-ubuntu_0.2.0_all.deb", "wb") as out:
    out.write(b"!<arch>\n")
    for name, content in [
        ("debian-binary", b"2.0\n"),
        ("control.tar.xz", archive({"control": CONTROL.encode()})),
        ("data.tar.xz", archive(files))
    ]:
        out.write(f"{name:<16}{0:<12}{0:<6}{0:<6}{'100644':<8}{len(content):<10}`\n".encode("ascii"))
        out.write(content)
        if len(content) % 2:
            out.write(b"\n")
