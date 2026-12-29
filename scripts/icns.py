"""Pack PNG representations into the standard macOS ICNS container."""
import struct
from pathlib import Path

def chunk(tag, blob):
    return struct.pack(">4sI", tag.encode(), len(blob) + 8) + blob

parts = []
for size, standard, retina in [(16,"icp4","ic11"), (32,"icp5","ic12"), (128,"ic07","ic13"),
                               (256,"ic08","ic14"), (512,"ic09","ic10")]:
    for suffix, tag in [("", standard), ("@2x", retina)]:
        pic = Path(f"build/DeskRelay.iconset/icon_{size}x{size}{suffix}.png")
        parts.append(chunk(tag, pic.read_bytes()))
Path("build/DeskRelay.app/Contents/Resources/DeskRelay.icns").write_bytes(chunk("icns", b"".join(parts)))
