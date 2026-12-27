"""Build and parse packets for communicating with Elfcast (05ac:12ad).

An element consists of its total length (4 bytes), a reversed 4-character tag, and payload.
Numbers are little-endian. Protocol reference: https://github.com/msonrm/elf-monitor
"""
import struct

NS = 1_000_000_000
PING = struct.pack("<I4sII", 16, b"gnip", 1, 1)


def tag(name: str) -> bytes:
    return name.encode("ascii")[::-1]


def element(name: str, payload: bytes) -> bytes:
    return struct.pack("<I4s", 8 + len(payload), tag(name)) + payload


# --- Dictionaries ---
def u32(v: int) -> bytes:
    return element("nmbv", struct.pack("<BI", 3, v))


def u64(v: int) -> bytes:
    return element("nmbv", struct.pack("<BQ", 4, v))


def f64(v: float) -> bytes:
    return element("nmbv", struct.pack("<Bd", 6, v))


def boolean(v: bool) -> bytes:
    return element("bulv", bytes([v]))


def string(v: str) -> bytes:
    return element("strv", v.encode())


def entries(items: dict) -> bytes:
    """Encode a sequence of keys (strings or numbers) and prebuilt values."""
    out = b""
    for key, value in items.items():
        k = element("idxk", struct.pack("<H", key)) if isinstance(key, int) else element("strk", key.encode())
        out += element("keyv", k + value)
    return out


def dictionary(items: dict, name: str = "dict") -> bytes:
    return element(name, entries(items))


# --- Timing and video format ---
def cmtime(value: int, scale: int = NS, flags: int = 1) -> bytes:
    return struct.pack("<qIIq", value, scale, flags, 0)


def cmtime_dict(value: int, scale: int) -> bytes:
    return dictionary({"flags": u32(1), "value": u64(value), "timescale": u32(scale), "epoch": u64(0)})


def video_format(width: int, height: int, avcc: bytes) -> bytes:
    extensions = dictionary({
        80: string("ITU_R_709_2"),  # Color primaries
        75: string("IEC_sRGB"),     # Transfer function
        49: dictionary({105: element("datv", avcc)}),
        52: string("H.264"),
        71: string("ITU_R_709_2"),  # YCbCr matrix
        84: boolean(True),
    }, "extn")
    return element("fdsc",
                   element("mdia", tag("vide"))
                   + element("vdim", struct.pack("<II", width, height))
                   + element("codc", tag("avc1"))
                   + extensions)


# --- Packets ---
def sync(subtype: str, clock_ref: int, corr: int, payload: bytes = b"") -> bytes:
    return element("sync", struct.pack("<Q4sQ", clock_ref, tag(subtype), corr) + payload)


def asyn(subtype: str, ref: int, payload: bytes = b"") -> bytes:
    return element("asyn", struct.pack("<Q4s", ref, tag(subtype)) + payload)


def cwpa(corr: int, clock: int) -> bytes:
    return sync("cwpa", 1, corr, struct.pack("<Q", clock))


def cvrp(corr: int, clock: int, fmt: bytes) -> bytes:
    return sync("cvrp", 1, corr, struct.pack("<Q", clock) + dictionary({
        "PreparedQueueHighWaterLevel": cmtime_dict(5, 30),
        "PreparedQueueLowWaterLevel": cmtime_dict(3, 30),
        "FormatDescription": fmt,
    }))


def sprp(ref: int, key: str, value: bool) -> bytes:
    return asyn("sprp", ref, entries({key: boolean(value)}))


def tbas(ref: int, timebase: int) -> bytes:
    return asyn("tbas", ref, struct.pack("<Q", timebase))


def tjmp(ref: int) -> bytes:
    zero = struct.pack("<qqIIq", 0, 0, 1, 1, 0)
    return asyn("tjmp", ref, zero + zero[8:])


def srat(ref: int) -> bytes:
    return asyn("srat", ref, struct.pack("<ff", 1, 1) + cmtime(0))


def feed(ref: int, sample: bytes, pts_ns: int, width: int, height: int,
         keyframe: bool, fmt: bytes | None, fps: int) -> bytes:
    """Encode one video frame. Include fmt only with the first frame."""
    rect = dictionary({46: f64(width), 47: f64(height), 45: f64(0), 44: f64(0)})
    attachments = dictionary({
        28: dictionary({46: f64(width), 47: f64(width)}),
        29: u32(0),
        26: rect,
        27: rect,
    }, "satt")
    flags = {4: boolean(False)} if keyframe else {0: boolean(True), 4: boolean(True)}
    pts = cmtime(pts_ns)
    return asyn("feed", ref, element("sbuf",
                element("opts", pts)
                + element("stia", cmtime(1, fps) + pts + cmtime(0, 0, 0))
                + element("sdat", sample)
                + element("nsmp", struct.pack("<I", 1))
                + element("ssiz", struct.pack("<I", len(sample)))
                + (fmt or b"")
                + attachments
                + element("sary", dictionary(flags))))


def describe(packet: bytes) -> str:
    kind = packet[4:8][::-1].decode("latin-1")
    if kind in ("sync", "asyn") and len(packet) >= 20:
        kind += "/" + packet[16:20][::-1].decode("latin-1")
    return kind


# --- H.264 ---
def split_annexb(data: bytes) -> list[bytes]:
    """Split start-code-delimited data into NAL units."""
    return [nal.rstrip(b"\0") for nal in data.split(b"\0\0\1")[1:]]


def make_avcc(extradata: bytes) -> bytes:
    """Build avcC from SPS/PPS (for Baseline/Main profiles)."""
    nals = split_annexb(extradata)
    sps = next(n for n in nals if n[0] & 0x1F == 7)
    pps = next(n for n in nals if n[0] & 0x1F == 8)
    return (bytes([1]) + sps[1:4] + b"\xff\xe1" + struct.pack(">H", len(sps)) + sps
            + b"\x01" + struct.pack(">H", len(pps)) + pps)


def make_sample(data: bytes) -> bytes:
    """Join video NAL units with 4-byte lengths, excluding SEI/SPS/PPS/AUD."""
    return b"".join(struct.pack(">I", len(n)) + n
                    for n in split_annexb(data) if n[0] & 0x1F not in (6, 7, 8, 9))
