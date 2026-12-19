"""Ayudas para las pruebas del coach (Spec-032): arman .osr y .osu sintéticos (ningún replay real en el repo)."""

import json
import lzma
import struct


def _string(s: str) -> bytes:
    if s is None:
        return b"\x00"
    raw = s.encode("utf-8")
    out, n = b"", len(raw)
    while True:
        b = n & 0x7F
        n >>= 7
        out += bytes([b | (0x80 if n else 0)])
        if not n:
            break
    return b"\x0b" + out + raw


def frames_text(frames: list[tuple[float, float, float, int]]) -> str:
    """frames con tiempo ABSOLUTO -> texto 'w|x|y|z' con los dos frames de relleno de stable."""
    parts = ["0|256|-500|0", "-1|256|-500|0"]
    t = -1.0
    for ft, x, y, k in frames:
        parts.append(f"{ft - t:g}|{x:g}|{y:g}|{k}")
        t = ft
    parts.append("-12345|0|0|0")
    return ",".join(parts) + ","


def make_osr(
    frames,
    *,
    md5="0" * 32,
    player="tester",
    counts=(0, 0, 0, 0),
    combo=0,
    mods=0,
    mode=0,
    version=20240101,
    life="",
    lazer: dict | None = None,
    raw_frames: bytes | None = None,
) -> bytes:
    c300, c100, c50, miss = counts
    body = bytes([mode]) + struct.pack("<i", version) + _string(md5) + _string(player) + _string("r" * 32)
    body += struct.pack("<hhhhhh", c300, c100, c50, 0, 0, miss)
    body += struct.pack("<i", 123456) + struct.pack("<h", combo) + b"\x00" + struct.pack("<i", mods)
    body += _string(life) + struct.pack("<q", 638000000000000000)
    data = (
        raw_frames if raw_frames is not None else lzma.compress(frames_text(frames).encode(), format=lzma.FORMAT_ALONE)
    )
    body += struct.pack("<i", len(data)) + data + struct.pack("<q", 0)
    if lazer is not None:
        block = lzma.compress(json.dumps(lazer).encode(), format=lzma.FORMAT_ALONE)
        body += struct.pack("<i", len(block)) + block
    return body


def make_osu(objects: str, cs=4, od=8, ar=9, sv=1.4, tick=1, beat=500.0, extra_events: str = "") -> str:
    return (
        "osu file format v14\n\n[General]\nStackLeniency: 0.7\n\n[Metadata]\nTitle:Test\nArtist:Someone\nVersion:Hard\n\n"
        f"[Difficulty]\nHPDrainRate:5\nCircleSize:{cs}\nOverallDifficulty:{od}\nApproachRate:{ar}\n"
        f"SliderMultiplier:{sv}\nSliderTickRate:{tick}\n\n[Events]\n{extra_events}\n"
        f"[TimingPoints]\n0,{beat},4,2,0,100,1,0\n\n[HitObjects]\n{objects}\n"
    )
