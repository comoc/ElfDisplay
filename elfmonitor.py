"""Mirror a selected area of the screen to Elfcast.

  uv run elfmonitor.py                     Select an area by dragging
  uv run elfmonitor.py --region X,Y,WIDTH  Mirror a specified area (height follows the aspect ratio)
"""
import argparse
import queue
import struct
import sys
import threading
import time
import tkinter as tk
from collections import defaultdict
from fractions import Fraction

import av
import libusb_package
import mss
import numpy as np
import usb.core
import usb.util
from av.video.reformatter import ColorRange, Colorspace, Interpolation
from mss.exception import ScreenShotError

import elfproto as P

VID, PID = 0x05AC, 0x12AD
WIDTH, HEIGHT, FPS = 240, 296, 30
EP_IN, EP_OUT = 0x81, 0x01

# Locally assigned correlation identifiers; the values have no special meaning.
CORR_AUDIO, CORR_VIDEO, CORR_TIME = 0x1010, 0x1020, 0x1030
CLOCK_AUDIO, CLOCK_VIDEO, TIMEBASE = 0x2010, 0x2020, 0x2030


class MonitorError(Exception):
    pass


class Monitor:
    def __init__(self):
        self.dev = usb.core.find(idVendor=VID, idProduct=PID, backend=libusb_package.get_libusb1_backend())
        if self.dev is None:
            raise MonitorError("Monitor not found. Check the USB connection.")
        try:
            usb.util.claim_interface(self.dev, 0)
        except (usb.core.USBError, NotImplementedError) as e:
            usb.util.dispose_resources(self.dev)
            raise MonitorError(f"Unable to open the monitor. Close any app using it, such as a Chrome page ({e})")
        self.replies = defaultdict(queue.Queue)
        self.need = 0
        self.running = True
        self.reader = threading.Thread(target=self._read_loop, daemon=True)
        self.reader.start()

    def _read_loop(self):
        buf = b""
        while self.running:
            try:
                buf += self.dev.read(EP_IN, 16384, timeout=500).tobytes()
            except usb.core.USBTimeoutError:
                continue
            except usb.core.USBError:
                return  # The sender detects disconnection when a write fails.
            while len(buf) >= 4:
                size = struct.unpack_from("<I", buf)[0]
                if size < 8 or size > 1 << 20:
                    buf = b""
                    break
                if len(buf) < size:
                    break
                self._on_packet(buf[:size])
                buf = buf[size:]

    def _on_packet(self, packet):
        kind = P.describe(packet)
        if kind == "rply":
            self.replies[struct.unpack_from("<Q", packet, 8)[0]].put(packet)
        elif kind == "asyn/need":
            self.need += 1

    def send(self, packet):
        self.dev.write(EP_OUT, packet, timeout=2000)

    def request(self, packet):
        """Send a sync request and wait for a reply, returning its clockRef if present."""
        corr = struct.unpack_from("<Q", packet, 20)[0]
        self.send(packet)
        try:
            reply = self.replies[corr].get(timeout=3)
        except queue.Empty:
            raise MonitorError(f"No reply to {P.describe(packet)}. Reconnect the monitor.")
        return struct.unpack_from("<Q", reply, 20)[0] if len(reply) == 28 else None

    def handshake(self, avcc):
        self.fmt = P.video_format(WIDTH, HEIGHT, avcc)
        self.send(P.PING)
        self.request(P.cwpa(CORR_AUDIO, CLOCK_AUDIO))
        time.sleep(0.3)  # Wait for the monitor notification (hpd1).
        self.ref = self.request(P.cvrp(CORR_VIDEO, CLOCK_VIDEO, self.fmt))
        self.send(P.sprp(self.ref, "ObeyEmptyMediaMarkers", True))
        self.send(P.sprp(self.ref, "RenderEmptyMedia", False))
        clock = self.request(P.sync("clok", self.ref, CORR_VIDEO))
        self.request(P.sync("time", clock, CORR_TIME))
        self.send(P.tbas(self.ref, TIMEBASE))
        self.send(P.tjmp(self.ref))
        self.send(P.srat(self.ref))

    def send_frame(self, sample, pts_ns, keyframe):
        self.send(P.feed(self.ref, sample, pts_ns, WIDTH, HEIGHT, keyframe, self.fmt, FPS))
        self.fmt = None  # Send the video format only with the first frame.

    def close(self):
        self.running = False
        self.reader.join(1)
        usb.util.dispose_resources(self.dev)


class Encoder:
    def __init__(self):
        c = av.CodecContext.create("libx264", "w")
        c.width, c.height, c.pix_fmt = WIDTH, HEIGHT, "yuv420p"
        c.time_base = Fraction(1, 1_000_000)
        c.framerate = Fraction(FPS)
        c.bit_rate = 1_500_000
        c.gop_size = FPS
        c.max_b_frames = 0
        c.thread_count = 1  # Encode each frame as a single slice.
        c.flags |= av.codec.context.Flags.global_header
        c.options = {"preset": "veryfast", "tune": "zerolatency", "profile": "main"}
        c.open()
        self.codec = c
        self.avcc = P.make_avcc(bytes(c.extradata))

    def encode(self, bgra, pts_us):
        """Scale and encode a BGRA image; return the sample and whether it is a keyframe."""
        frame = av.VideoFrame.from_ndarray(bgra, format="bgra").reformat(
            WIDTH, HEIGHT, "yuv420p", dst_colorspace=Colorspace.ITU709,
            dst_color_range=ColorRange.MPEG, interpolation=Interpolation.AREA)
        frame.pts, frame.time_base = pts_us, self.codec.time_base
        frame.pict_type = 0  # Let the encoder choose between I and P frames.
        packet, = self.codec.encode(frame)
        return P.make_sample(bytes(packet)), packet.is_keyframe


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    class CURSORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD),
                    ("hCursor", wintypes.HANDLE), ("ptScreenPos", wintypes.POINT)]

    class ICONINFO(ctypes.Structure):
        _fields_ = [("fIcon", wintypes.BOOL), ("xHotspot", wintypes.DWORD), ("yHotspot", wintypes.DWORD),
                    ("hbmMask", wintypes.HANDLE), ("hbmColor", wintypes.HANDLE)]

    user32, gdi32 = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
    user32.GetIconInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(ICONINFO)]
    user32.DrawIconEx.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_int, wintypes.HANDLE, ctypes.c_int,
                                  ctypes.c_int, wintypes.UINT, wintypes.HANDLE, wintypes.UINT]
    gdi32.CreateCompatibleDC.argtypes = [wintypes.HANDLE]
    gdi32.CreateCompatibleDC.restype = wintypes.HANDLE
    gdi32.CreateDIBSection.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.UINT,
                                       ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD]
    gdi32.CreateDIBSection.restype = wintypes.HANDLE
    gdi32.SelectObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    gdi32.DeleteObject.argtypes = [wintypes.HANDLE]


class Capture:
    """Capture a screen area, drawing the mouse cursor on Windows only."""

    def __init__(self, region):
        self.region = region
        self.screen = mss.MSS()
        width, height = region["width"], region["height"]
        self.image = np.empty((height, width, 4), dtype=np.uint8)
        if sys.platform == "win32":
            self._setup_windows_cursor(width, height)

    def _setup_windows_cursor(self, width, height):
        # Keep a top-down 32-bit BGRA bitmap available for drawing the cursor with GDI.
        header = struct.pack("<IiiHHIIiiII", 40, width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
        bits = ctypes.c_void_p()
        self.dc = gdi32.CreateCompatibleDC(None)
        bitmap = gdi32.CreateDIBSection(self.dc, header, 0, ctypes.byref(bits), None, 0)
        if not bitmap:
            raise MemoryError("Unable to create the screen capture bitmap.")
        gdi32.SelectObject(self.dc, bitmap)
        buffer = (ctypes.c_uint8 * (width * height * 4)).from_address(bits.value)
        self.image = np.frombuffer(buffer, np.uint8).reshape(height, width, 4)

    def grab(self):
        try:
            shot = self.screen.grab(self.region)
        except ScreenShotError:
            return self.image  # Reuse the previous frame when capture is unavailable, e.g. while locked.
        self.image[:] = np.frombuffer(shot.raw, np.uint8).reshape(self.image.shape)
        if sys.platform == "win32":
            info = CURSORINFO(cbSize=ctypes.sizeof(CURSORINFO))
            if user32.GetCursorInfo(ctypes.byref(info)) and info.flags == 1:  # 1 means visible.
                self.draw_cursor(info.hCursor, info.ptScreenPos.x, info.ptScreenPos.y)
        return self.image

    def draw_cursor(self, cursor, x, y):
        icon = ICONINFO()
        if not user32.GetIconInfo(cursor, ctypes.byref(icon)):
            return
        gdi32.DeleteObject(icon.hbmMask)
        gdi32.DeleteObject(icon.hbmColor)
        user32.DrawIconEx(self.dc, x - self.region["left"] - icon.xHotspot, y - self.region["top"] - icon.yHotspot,
                          cursor, 0, 0, 0, None, 3)  # 3 = DI_NORMAL
        gdi32.GdiFlush()


def region_from_width(left, top, width):
    return {"left": left, "top": top, "width": width, "height": round(width * HEIGHT / WIDTH)}


def parse_region(text):
    try:
        left, top, width = map(int, text.split(","))
    except ValueError:
        raise argparse.ArgumentTypeError("Use the format X,Y,WIDTH.")
    if width < 16:
        raise argparse.ArgumentTypeError("WIDTH must be at least 16.")
    return region_from_width(left, top, width)


def select_region():
    """Show a translucent overlay to select an area at a fixed aspect ratio; Esc cancels."""
    if sys.platform == "win32":
        import ctypes
        metrics = ctypes.windll.user32.GetSystemMetrics
        x0, y0, w, h = (metrics(i) for i in (76, 77, 78, 79))  # Bounding rectangle of all monitors.
    else:
        with mss.MSS() as screen:
            monitor = screen.monitors[1] if len(screen.monitors) > 1 else screen.monitors[0]
        x0, y0 = monitor["left"], monitor["top"]
        w, h = monitor["width"], monitor["height"]
    root = tk.Tk()
    root.overrideredirect(True)
    root.geometry(f"{w}x{h}+{x0}+{y0}")
    root.attributes("-alpha", 0.35, "-topmost", True)
    canvas = tk.Canvas(root, bg="black", cursor="crosshair", highlightthickness=0)
    canvas.pack(fill="both", expand=True)
    rect = canvas.create_rectangle(0, 0, 0, 0, outline="white", width=4, fill="#4080ff")
    start, result = None, None

    def press(e):
        nonlocal start
        start = (e.x, e.y)

    def drag(e):
        nonlocal result
        if start is None:
            return
        width = max(abs(e.x - start[0]), round(abs(e.y - start[1]) * WIDTH / HEIGHT))
        height = round(width * HEIGHT / WIDTH)
        left = start[0] if e.x >= start[0] else start[0] - width
        top = start[1] if e.y >= start[1] else start[1] - height
        canvas.coords(rect, left, top, left + width, top + height)
        result = region_from_width(left + x0, top + y0, width) if width >= 16 else None

    def cancel(_):
        nonlocal result
        result = None
        root.destroy()

    canvas.bind("<ButtonPress-1>", press)
    canvas.bind("<B1-Motion>", drag)
    canvas.bind("<ButtonRelease-1>", lambda _: result and root.destroy())
    root.bind("<Escape>", cancel)
    root.focus_force()
    root.mainloop()
    return result


def connect():
    encoder = Encoder()  # A new encoder always starts with a keyframe.
    monitor = Monitor()
    try:
        monitor.handshake(encoder.avcc)
    except BaseException:
        monitor.close()
        raise
    return encoder, monitor


def reconnect():
    while True:
        time.sleep(1)
        try:
            return connect()
        except (MonitorError, usb.core.USBError):
            pass


def stream(encoder, monitor, capture):
    start = due = report = time.perf_counter()
    frames = 0
    while True:
        image = capture.grab()
        pts_us = int((time.perf_counter() - start) * 1e6)
        sample, keyframe = encoder.encode(image, pts_us)
        monitor.send_frame(sample, pts_us * 1000, keyframe)
        frames += 1
        now = time.perf_counter()
        if now - report >= 5:
            print(f"\r{frames / (now - report):.1f} fps  (monitor requests: {monitor.need})", end="", flush=True)
            frames, report = 0, now
        due = max(due + 1 / FPS, now)  # Do not try to catch up after falling behind.
        time.sleep(due - now)


def mirror(region):
    capture = Capture(region)
    try:
        encoder, monitor = connect()
        while True:
            print("Mirroring. Press Ctrl+C to stop.", flush=True)
            try:
                stream(encoder, monitor, capture)
            except usb.core.USBError as e:
                print(f"\nMonitor disconnected. Waiting to reconnect ({e})", flush=True)
            finally:
                monitor.close()
            encoder, monitor = reconnect()
    except KeyboardInterrupt:
        print("\nStopped.")
    except (MonitorError, usb.core.USBError) as e:
        raise SystemExit(str(e))


def main():
    parser = argparse.ArgumentParser(description="Mirror a screen area to Elfcast.")
    parser.add_argument("--region", type=parse_region, metavar="X,Y,WIDTH",
                        help="Capture area in physical pixels. Drag to select if omitted. "
                             "If X is negative, use =, e.g. --region=-100,0,480.")
    args = parser.parse_args()
    if sys.platform == "win32":
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except AttributeError:
            ctypes.windll.user32.SetProcessDPIAware()
    region = args.region or select_region()
    if region is None:
        return
    print("Selected area: --region={left},{top},{width}".format(**region))
    mirror(region)


if __name__ == "__main__":
    main()
