"""Makes sample.pcap, a few messages to try protocol.json on: python sample.py"""
import struct
from pathlib import Path

from hearthglyph.bench.pcap import build, write_pcap

HERE = Path(__file__).parent
NAME = b"\x05porch"


def messages() -> list[bytes]:
    """What a station might send."""
    readings = struct.pack("!IB", 1765900000, 3) + b"".join(struct.pack("!Bh", what, value) for what, value in ((1, -35), (2, 124), (3, 0)))
    return [b"WX\x01" + NAME, b"WX\x02" + NAME + readings, b"WX\x03" + NAME]


def write(path: Path = HERE / "sample.pcap") -> Path:
    write_pcap(path, [(1765900000 + i, build("192.168.1.30", "192.168.1.2", "udp", 50000, 4210, m)) for i, m in enumerate(messages())])
    return path


if __name__ == "__main__":
    print(f"wrote {write()}")
