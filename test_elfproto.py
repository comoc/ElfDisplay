"""Compare packets byte-for-byte with golden.txt from elf-monitor's make_golden.js."""
from pathlib import Path

import pytest

import elfproto as P

GOLDEN = dict(line.split(" ", 1) for line in
              Path(__file__).with_name("golden.txt").read_text().splitlines())
AVCC = bytes.fromhex("01640028ffe1000a676400281234567890ab01000468ee3c80")
SDAT = bytes.fromhex("0000000965888400aabbccddee")
REF, BIG = 0x7E1F00020000, 0xFFFF000012345678
FMT = P.video_format(240, 296, AVCC)

PACKETS = {
    "ping": P.PING,
    "cwpa": P.cwpa(0x7E1F00000010, 0x7E1F00010000),
    "cvrp": P.cvrp(0x7E1F00000020, REF, FMT),
    "clok": P.sync("clok", BIG, 0x7E1F00000020),
    "time": P.sync("time", BIG, 0x7E1F00000030),
    "sprp_obey": P.sprp(BIG, "ObeyEmptyMediaMarkers", True),
    "sprp_render": P.sprp(BIG, "RenderEmptyMedia", False),
    "tbas": P.tbas(BIG, 0x7E1F00030000),
    "tjmp": P.tjmp(BIG),
    "srat": P.srat(BIG),
    "fdsc": FMT,
    "feed_key": P.feed(REF, SDAT, 1234567890, 240, 296, True, FMT, 30),
    "feed_delta": P.feed(REF, SDAT, 1267901223, 240, 296, False, None, 30),
}


@pytest.mark.parametrize("name", PACKETS)
def test_packet_matches_reference(name):
    assert PACKETS[name].hex() == GOLDEN[name]


def test_annexb_conversion():
    sps, pps, idr = bytes.fromhex("674d0014ab"), bytes.fromhex("68ee3c80"), bytes.fromhex("65888401")
    stream = b"\0\0\0\1" + sps + b"\0\0\0\1" + pps + b"\0\0\1" + idr
    assert P.make_avcc(stream).hex() == "014d0014ffe10005" + sps.hex() + "010004" + pps.hex()
    assert P.make_sample(stream) == b"\0\0\0\4" + idr


def test_ndi_bgra_frame_conversion():
    from types import SimpleNamespace

    import numpy as np

    import NDIlib
    from elfmonitor import ndi_frame_to_bgra

    frame = SimpleNamespace(
        xres=2,
        yres=1,
        line_stride_in_bytes=8,
        FourCC=NDIlib.FOURCC_VIDEO_TYPE_BGRX,
        data=np.array([[1, 2, 3, 4], [5, 6, 7, 8]], dtype=np.uint8).tobytes(),
    )

    result = ndi_frame_to_bgra(frame)
    assert result.shape == (1, 2, 4)
    assert result.dtype == np.uint8
    assert result.tolist() == [[[1, 2, 3, 4], [5, 6, 7, 8]]]
