import collections
import ctypes
import json
import os
import queue
import re
import shutil
import sys
import tempfile
import threading
import tkinter as tk
import urllib.request
import webbrowser
import zipfile
from tkinter import font as tkfont
from tkinter import ttk

import comtypes
import winsound
from comtypes import CLSCTX_ALL
from ctypes import POINTER, cast
from pycaw.api.audioclient import ISimpleAudioVolume
from pycaw.api.audiopolicy import IAudioSessionControl2, IAudioSessionManager2
from pycaw.api.endpointvolume import IAudioEndpointVolume
from pycaw.api.mmdeviceapi import IMMDeviceEnumerator
from pycaw.constants import CLSID_MMDeviceEnumerator
from pycaw.utils import AudioUtilities
from pynput import keyboard, mouse

try:
    import sounddevice as sd
except Exception:  
    sd = None

APP_NAME = "2Talk Plugin - roojai studio  v0.1"  
ICON_FILE = "icon.ico"
APP_DIR = os.path.dirname(sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__))
CONFIG_PATH = os.path.join(APP_DIR, "ptt_config.json")
DEFAULT_CONFIG = {"hotkey": "key:f8", "mode": "hold", "beep": True, "mic_id": None, "scope": "virtual"}
DEFAULT_MIC_LABEL = "ไมค์เริ่มต้นของ Windows (Default)"
VBCABLE_URL = "https://vb-audio.com/Cable/"
VBCABLE_ZIP_FMT = "https://download.vb-audio.com/Download_CABLE/VBCABLE_Driver_Pack%d.zip"
VBCABLE_FALLBACK_PACKS = (45, 43) 

FONT_NAME = ""                   
FONT_FALLBACK = "Leelawadee UI"  
FONT_DIR = "fonts"               
FONT_SIZE = 11                  
TITLE_SIZE = 13                  

HELP_TITLE = "วิธีใช้งาน"
HELP_CREDIT = "ทีมงานระบบ Roojai Studio"  
HELP_TEXT = (
    "1. กดปุ่ม \"ติดตั้ง\" ในกรอบ VB-Cable (ครั้งแรกครั้งเดียว) แล้วรีสตาร์ตเครื่อง\n"
    "2. เลือกไมค์ที่ใช้พูดในกรอบ \"เลือกไมโครโฟนของคุณ\"\n"
    "3. คลิกช่องใน \"ตั้งค่าปุ่มที่ต้องการกดพูด\" แล้วกดปุ่มที่ต้องการ (กด Esc เพื่อยกเลิก)\n"
    "4. เลือกโหมด\n"
    "    • Hold = กดค้างไว้ตอนพูด ปล่อยแล้วไมค์ปิด\n"
    "    • Toggle = กดครั้งเดียวเปิด กดอีกครั้งปิด\n"
    "5. กดปุ่มเล่น (▷) ด้านบนเพื่อเปิดใช้งาน\n"
    "6. ในแอปที่จะพูด (เช่น แอปไลฟ์) ให้เลือกไมค์เป็น CABLE Output\n"
    "7. กดปุ่มพูดที่ตั้งไว้ ไอคอนไมค์เขียว ON = กำลังส่งเสียง, แดง OFF = ไมค์ปิด\n"
    "\n"
    "ปุ่มระฆัง = เปิด/ปิดเสียงบี๊บตอนกดพูด\n"
    "ถ้าเลือก \"ทั้งเครื่อง\" จะไม่ใช้ VB-Cable แต่ทุกแอปจะโดน mute ไปด้วย\n"
    "เมื่อเลิกใช้ กดปุ่มหยุด (□) เพื่อคืนค่าไมค์ให้เป็นปกติ"
)


def ttf_family(path):
    """Read the family name straight from a .ttf/.otf file (no extra libraries needed)."""
    import struct
    try:
        with open(path, "rb") as f:
            data = f.read()
        num = struct.unpack(">H", data[4:6])[0]
        for i in range(num):
            tag, _, off, _ = struct.unpack(">4sIII", data[12 + 16 * i:28 + 16 * i])
            if tag != b"name":
                continue
            _, count, str_off = struct.unpack(">HHH", data[off:off + 6])
            recs = {}
            for j in range(count):
                plat, enc, lang, nid, ln, so = struct.unpack(">6H", data[off + 6 + 12 * j:off + 18 + 12 * j])
                raw = data[off + str_off + so:off + str_off + so + ln]
                if plat == 3:
                    text = raw.decode("utf-16-be", "ignore")
                elif plat == 1:
                    text = raw.decode("mac_roman", "ignore")
                else:
                    continue
                if text and (nid, plat == 3 and lang == 0x409) not in recs:
                    recs[(nid, plat == 3 and lang == 0x409)] = text
                    recs.setdefault((nid, None), text)
            for nid in (1, 16, 4):  
                for key in ((nid, True), (nid, None)):
                    if key in recs:
                        return recs[key].strip()
    except Exception:
        pass
    return ""


def auto_font_name(base):
    """Family name of the first .ttf/.otf in the fonts folder (fallback: fonts/fontname.txt)."""
    folder = os.path.join(base, FONT_DIR)
    try:
        for fn in sorted(os.listdir(folder)):
            if fn.lower().endswith((".ttf", ".otf")):
                name = ttf_family(os.path.join(folder, fn))
                if name:
                    return name
    except Exception:
        pass
    try:
        with open(os.path.join(folder, "fontname.txt"), encoding="utf-8") as f:
            return f.read().strip()
    except Exception:
        return ""


def load_private_fonts(base):
    """Load .ttf/.otf from the fonts folder for this program only (no install needed)."""
    folder = os.path.join(base, FONT_DIR)
    if not os.path.isdir(folder):
        return
    for fn in os.listdir(folder):
        if fn.lower().endswith((".ttf", ".otf")):
            try:
                ctypes.windll.gdi32.AddFontResourceExW(os.path.join(folder, fn), 0x10, 0)  
            except Exception:
                pass


def _enumerator():
    comtypes.CoInitialize()
    return comtypes.CoCreateInstance(
        CLSID_MMDeviceEnumerator, IMMDeviceEnumerator, comtypes.CLSCTX_INPROC_SERVER
    )


def list_mics():
    """Return [(device_id, friendly_name), ...] for all active recording devices."""
    result = []
    try:
        enumerator = _enumerator()
        coll = enumerator.EnumAudioEndpoints(1, 1)  
        for i in range(coll.GetCount()):
            dev = coll.Item(i)
            dev_id = dev.GetId()
            try:
                name = AudioUtilities.CreateDevice(dev).FriendlyName
            except Exception:
                name = None
            result.append((dev_id, name or ("ไมค์ " + str(i + 1))))
    except Exception:
        pass
    return result


def set_mic_mute(mute: bool, device_id=None) -> bool:
    """Mute/unmute a whole recording device (affects ALL apps). device_id=None -> Windows default mic."""
    try:
        enumerator = _enumerator()
        if device_id:
            dev = enumerator.GetDevice(device_id)
        else:
            dev = enumerator.GetDefaultAudioEndpoint(1, 1)  
        iface = dev.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
        vol = cast(iface, POINTER(IAudioEndpointVolume))
        vol.SetMute(1 if mute else 0, None)
        return True
    except Exception:
        return False


def unmute_all_capture_sessions():
    """Safety: clear any per-app mic mute left behind by an earlier version of this tool."""
    try:
        enumerator = _enumerator()
        coll = enumerator.EnumAudioEndpoints(1, 1)
        for i in range(coll.GetCount()):
            try:
                o = coll.Item(i).Activate(IAudioSessionManager2._iid_, CLSCTX_ALL, None)
                en = o.QueryInterface(IAudioSessionManager2).GetSessionEnumerator()
                for j in range(en.GetCount()):
                    ctl = en.GetSession(j)
                    if ctl is None:
                        continue
                    ctl2 = ctl.QueryInterface(IAudioSessionControl2)
                    if not ctl2.GetProcessId():
                        continue
                    try:
                        ctl2.QueryInterface(ISimpleAudioVolume).SetMute(0, None)
                    except Exception:
                        pass
            except Exception:
                continue
    except Exception:
        pass

def _mme_devices():
    try:
        hostapis = sd.query_hostapis()
        devs = sd.query_devices()
    except Exception:
        return []
    mme = next((i for i, h in enumerate(hostapis) if h["name"] == "MME"), 0)
    return [(i, d) for i, d in enumerate(devs) if d["hostapi"] == mme]


def refresh_portaudio():
    """PortAudio reads the device list only once; re-read it so newly plugged mics / VB-Cable show up.
    Only call this while no stream is open."""
    try:
        sd._terminate()
        sd._initialize()
    except Exception:
        pass


def find_cable_output():
    for i, d in _mme_devices():
        if d["max_output_channels"] > 0 and "cable input" in d["name"].lower():
            return i
    return None


def find_input(friendly):
    """Find the sounddevice input matching a Windows friendly name (MME truncates names to 31 chars)."""
    cands = [(i, d) for i, d in _mme_devices()
             if d["max_input_channels"] > 0 and "cable" not in d["name"].lower()]
    if friendly:
        f = friendly.lower()
        for i, d in cands:
            n = d["name"].lower()
            if f.startswith(n) or n.startswith(f):
                return i
        return None  
    for i, d in cands: 
        if "sound mapper" in d["name"].lower():
            return i
    return cands[0][0] if cands else None


class Bridge:
    """Reads the real mic and writes it to the virtual cable. Sends silence unless `open` is True."""
    RATE = 48000
    BLOCK = 480  

    def __init__(self, in_idx, out_idx):
        self.open = False
        self.q = collections.deque(maxlen=12)
        self.silence = bytes(self.BLOCK * 2)
        self.ins = self.outs = None
        try:
            self.ins = sd.RawInputStream(samplerate=self.RATE, blocksize=self.BLOCK, device=in_idx,
                                         channels=1, dtype="int16", callback=self._in)
            self.outs = sd.RawOutputStream(samplerate=self.RATE, blocksize=self.BLOCK, device=out_idx,
                                           channels=1, dtype="int16", callback=self._out)
            self.ins.start()
            self.outs.start()
        except Exception:
            self.stop()
            raise

    def _in(self, indata, frames, time_info, status):
        self.q.append(bytes(indata) if self.open else self.silence)

    def _out(self, outdata, frames, time_info, status):
        try:
            data = self.q.popleft()
        except IndexError:
            data = self.silence
        if len(data) != len(outdata):
            data = bytes(len(outdata))
        outdata[:] = data

    def stop(self):
        for s in (self.ins, self.outs):
            try:
                if s is not None:
                    s.stop()
                    s.close()
            except Exception:
                pass
        self.ins = self.outs = None


def vbcable_urls():
    """Download links, newest first. The newest pack number is read from the official page."""
    nums = []
    try:
        req = urllib.request.Request(VBCABLE_URL, headers={"User-Agent": "Mozilla/5.0"})
        html = urllib.request.urlopen(req, timeout=15).read().decode("utf-8", "ignore")
        nums = sorted({int(n) for n in re.findall(r"VBCABLE_Driver_Pack(\d+)\.zip", html)}, reverse=True)
    except Exception:
        pass
    for n in VBCABLE_FALLBACK_PACKS:
        if n not in nums:
            nums.append(n)
    return [VBCABLE_ZIP_FMT % n for n in nums]


def download_vbcable():
    """Download + extract the official VB-Cable package. Returns path to the setup exe or None."""
    tmp = os.path.join(tempfile.gettempdir(), "vbcable_setup")
    for url in vbcable_urls():
        try:
            shutil.rmtree(tmp, ignore_errors=True)
            os.makedirs(tmp)
            zpath = os.path.join(tmp, "vbcable.zip")
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=30) as r, open(zpath, "wb") as f:
                shutil.copyfileobj(r, f)
            with zipfile.ZipFile(zpath) as z:
                z.extractall(tmp)
            for folder, _, files in os.walk(tmp):
                for fn in files:
                    if fn.lower() == "vbcable_setup_x64.exe":
                        return os.path.join(folder, fn)
        except Exception:
            continue
    return None


def key_id(k):
    if isinstance(k, keyboard.Key):
        return "key:" + k.name
    if isinstance(k, keyboard.KeyCode):
        
        if k.vk is not None:
            return "vk:" + str(k.vk)
        if k.char:
            return "char:" + k.char.lower()
    return None


def vk_name(vk):
    if 0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A:
        return chr(vk)
    if 0x60 <= vk <= 0x69:
        return "NUMPAD " + str(vk - 0x60)
    extra = {0xBA: ";", 0xBB: "=", 0xBC: ",", 0xBD: "-", 0xBE: ".", 0xBF: "/",
             0xC0: "`", 0xDB: "[", 0xDC: "\\", 0xDD: "]", 0xDE: "'"}
    return extra.get(vk, "VK " + str(vk))


def mouse_id(b):
    return "mouse:" + b.name


def pretty(kid):
    kind, _, val = kid.partition(":")
    if kind == "key":
        return val.upper().replace("_", " ")
    if kind == "char":
        return val.upper()
    if kind == "vk":
        return vk_name(int(val))
    if kind == "mouse":
        names = {"left": "เมาส์ซ้าย", "right": "เมาส์ขวา", "middle": "ล้อเมาส์",
                 "x1": "ปุ่มข้างเมาส์ (หลัง)", "x2": "ปุ่มข้างเมาส์ (หน้า)"}
        return names.get(val, "เมาส์ " + val)
    return kid


class StatusView(tk.Frame):
    """Mic icon + ON/OFF text. ON (green) = mic is open and sending, OFF (red) = mic is muted / app is off."""
    ON_COLOR = "#16a34a"
    OFF_COLOR = "#dc2626"

    def __init__(self, master, font, size=30):
        bg = master.winfo_toplevel().cget("bg")
        super().__init__(master, bg=bg)
        self.size = size
        self.bg = bg
        self.icon = tk.Canvas(self, width=size, height=size, bg=bg, highlightthickness=0, bd=0)
        self.icon.pack(side="left", padx=(0, 6))
        self.lbl = tk.Label(self, font=font, bg=bg)
        self.lbl.pack(side="left")
        self.lbl2 = tk.Label(self, font=(font[0], FONT_SIZE), bg=bg, fg="#6b7280")
        self.lbl2.pack(side="left", padx=(12, 0), pady=(3, 0))
        self.set_state(False)
        self.set_enabled(False)

    def set_enabled(self, enabled):
        """Text beside ON/OFF: tells whether the program itself has been switched on."""
        self.lbl2.config(text="เปิดใช้งานแล้ว" if enabled else "ยังไม่เปิดใช้งาน")

    def set_state(self, on):
        col = self.ON_COLOR if on else self.OFF_COLOR
        self.lbl.config(text="ON" if on else "OFF", fg=col)
        c = self.icon
        c.delete("all")
        k = self.size / 24.0
        w = round(1.5 * k, 1)

        def pts(*v):
            return [x * k for x in v]

        ln = dict(fill=col, width=w, capstyle="round", joinstyle="round")
        ar = dict(style="arc", outline=col, width=w)
        if on:  
            c.create_arc(*pts(7, 2, 17, 12), start=0, extent=180, **ar)
            c.create_line(*pts(7, 7, 7, 11), **ln)
            c.create_line(*pts(17, 7, 17, 11), **ln)
            c.create_arc(*pts(7, 6, 17, 16), start=180, extent=180, **ar)
            c.create_line(*pts(14, 7, 17, 7), **ln)
            c.create_line(*pts(14, 11, 17, 11), **ln)
            c.create_arc(*pts(4, 3, 20, 19), start=180, extent=180, **ar)
            c.create_line(*pts(12, 19, 12, 22), **ln)
            c.create_line(*pts(9, 22, 15, 22), **ln)
        else:  
            c.create_line(*pts(2, 2, 22, 22), **ln)
            c.create_arc(*pts(4, 3, 20, 19), start=180, extent=90, **ar)
            c.create_line(*pts(12, 19, 14.0, 18.8, 15.7, 18.2, 17.135, 17.135), smooth=True, **ln)
            c.create_line(*pts(12, 19, 12, 22), **ln)
            c.create_line(*pts(9, 22, 15, 22), **ln)
            c.create_line(*pts(20, 11, 19.8, 13.3, 18.642, 15.46), smooth=True, **ln)
            c.create_line(*pts(7, 6.98, 7, 11), **ln)
            c.create_arc(*pts(7, 6, 17, 16), start=180, extent=90, **ar)
            c.create_line(*pts(12, 16, 13.6, 15.9, 15.004, 14.972), smooth=True, **ln)
            c.create_line(*pts(16.439, 13.244, 16.9, 12.4, 17, 11), smooth=True, **ln)
            c.create_line(*pts(17, 11, 17, 6.98), **ln)
            c.create_arc(*pts(7, 2, 17, 12), start=0, extent=150, **ar)


class IconButton(tk.Canvas):
    """Line-icon toggle button: play icon when off, stop icon when on. Drawn as vectors (no image files)."""
    BASE = "#4b5563"
    ON_HOVER = "#16a34a"   
    OFF_HOVER = "#dc2626"  

    def __init__(self, master, command, size=38):
        bg = master.winfo_toplevel().cget("bg")
        super().__init__(master, width=size, height=size, bg=bg, highlightthickness=0, bd=0, cursor="hand2")
        self.size = size
        self.command = command
        self.active = False
        self.hover = False
        self.tip = "เปิดใช้งาน"
        self._tipwin = None
        self.bind("<Enter>", self._enter)
        self.bind("<Leave>", self._leave)
        self.bind("<Button-1>", self._click)
        self.draw()

    def _click(self, _e=None):
        self.command()

    def set_active(self, active):
        self.active = active
        self.tip = "ปิดใช้งาน (คืนค่าไมค์ปกติ)" if active else "เปิดใช้งาน"
        self.draw()
        if self.hover:
            self._hide_tip()
            self._show_tip()

    def _enter(self, _e):
        self.hover = True
        self.draw()
        self._show_tip()

    def _leave(self, _e):
        self.hover = False
        self.draw()
        self._hide_tip()

    def _show_tip(self):
        if self._tipwin is not None or not self.tip:
            return
        TRANSPARENT = "#010203"  
        fnt = tkfont.nametofont("TkDefaultFont")
        pad_x, pad_y, radius = 11, 6, 9
        width = fnt.measure(self.tip) + pad_x * 2
        height = fnt.metrics("linespace") + pad_y * 2
        w = tk.Toplevel(self)
        w.wm_overrideredirect(True)
        w.configure(bg=TRANSPARENT)
        try:
            w.wm_attributes("-transparentcolor", TRANSPARENT)
            w.wm_attributes("-topmost", True)
        except Exception:
            pass
        c = tk.Canvas(w, width=width, height=height, bg=TRANSPARENT, highlightthickness=0, bd=0)
        c.pack()
        x1, y1, x2, y2, r = 0, 0, width - 1, height - 1, radius
        c.create_polygon(x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2, x2 - r, y2,
                         x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
                         smooth=True, fill="#1f2937", outline="#1f2937")
        c.create_text(width / 2, height / 2, text=self.tip, fill="white", font="TkDefaultFont")
        x = self.winfo_rootx() + self.size - width
        y = self.winfo_rooty() + self.size + 4
        w.wm_geometry("+%d+%d" % (x, y))
        self._tipwin = w

    def _hide_tip(self):
        if self._tipwin is not None:
            try:
                self._tipwin.destroy()
            except Exception:
                pass
            self._tipwin = None

    def draw(self):
        self.delete("all")
        k = self.size / 24.0
        w = round(1.5 * k, 1)
        col = self.BASE
        if self.hover:
            col = self.OFF_HOVER if self.active else self.ON_HOVER

        def P(v):
            return v * k

        if not self.active:  
            box = (P(2), P(2), P(22), P(22))
            self.create_arc(*box, start=-90, extent=180, style="arc", outline=col, width=w)
            self.create_arc(*box, start=90, extent=180, style="arc", outline=col, width=w,
                            dash=(max(2, int(3.5 * k)), max(2, int(2.6 * k))))
            self.create_polygon(P(9.9), P(8.9), P(15.2), P(12), P(9.9), P(15.1),
                                fill="", outline=col, width=w, joinstyle="round")
        else:  
            r = 3.5
            ln = dict(fill=col, width=w, capstyle="round")
            self.create_line(P(22), P(12), P(22), P(22 - r), **ln)
            self.create_arc(P(22 - 2 * r), P(22 - 2 * r), P(22), P(22), start=-90, extent=90,
                            style="arc", outline=col, width=w)
            self.create_line(P(22 - r), P(22), P(2 + r), P(22), **ln)
            self.create_arc(P(2), P(22 - 2 * r), P(2 + 2 * r), P(22), start=180, extent=90,
                            style="arc", outline=col, width=w)
            self.create_line(P(2), P(22 - r), P(2), P(2 + r), **ln)
            self.create_arc(P(2), P(2), P(2 + 2 * r), P(2 + 2 * r), start=90, extent=90,
                            style="arc", outline=col, width=w)
            self.create_line(P(2 + r), P(2), P(22 - r), P(2), **ln)
            self.create_arc(P(22 - 2 * r), P(2), P(22), P(2 + 2 * r), start=0, extent=90,
                            style="arc", outline=col, width=w)
            self.create_line(P(22), P(2 + r), P(22), P(8), **ln)


class BellButton(IconButton):
    """Beep on/off button. Shows the current state: bell = beep is on, slashed bell = beep is off."""

    def __init__(self, master, command, size=38):
        super().__init__(master, command, size)
        self.set_active(False)

    def set_active(self, active):
        self.active = active
        self.tip = "เสียงบี๊บเปิดอยู่ (กดเพื่อปิด)" if active else "เสียงบี๊บปิดอยู่ (กดเพื่อเปิด)"
        self.draw()
        if self.hover:
            self._hide_tip()
            self._show_tip()

    def draw(self):
        self.delete("all")
        k = self.size / 24.0
        w = round(1.5 * k, 1)
        col = self.BASE
        if self.hover:
            col = self.ON_HOVER if self.active else self.OFF_HOVER

        def pts(*v):
            return [x * k for x in v]

        ln = dict(fill=col, width=w, capstyle="round", joinstyle="round")
        self.create_line(*pts(9.35, 21, 10.5, 21.8, 12, 22, 13.5, 21.8, 14.65, 21), smooth=True, **ln)
        if self.active:  
            self.create_line(*pts(2.3, 5.8, 2.7, 3.4, 4.3, 2.3), smooth=True, **ln)
            self.create_line(*pts(21.7, 5.8, 21.3, 3.4, 19.7, 2.3), smooth=True, **ln)
            self.create_arc(*pts(6, 2, 18, 14), start=0, extent=180, style="arc", outline=col, width=w)
            self.create_line(*pts(6, 8, 5.9, 11.2, 4.35, 14.6, 3.3, 16.4, 3.6, 16.95, 5.4, 17), smooth=True, **ln)
            self.create_line(*pts(5.4, 17, 18.6, 17), **ln)
            self.create_line(*pts(18.6, 17, 20.4, 16.95, 20.7, 16.4, 19.65, 14.6, 18.1, 11.2, 18, 8),
                             smooth=True, **ln)
        else:  
            self.create_arc(*pts(6, 2, 18, 14), start=0, extent=124, style="arc", outline=col, width=w)
            self.create_line(*pts(18, 8, 18.1, 10.2, 18.65, 13.03), smooth=True, **ln)
            self.create_line(*pts(6.26, 6.26, 6, 8, 5.9, 11.2, 4.35, 14.6, 3.3, 16.4, 3.6, 16.95, 5.4, 17),
                             smooth=True, **ln)
            self.create_line(*pts(5.4, 17, 17, 17), **ln)
            self.create_line(*pts(21, 21, 3, 3), **ln)


def round_rect(c, x1, y1, x2, y2, r, **kw):
    """Rounded rectangle on a canvas."""
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2, x2 - r, y2,
           x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return c.create_polygon(pts, smooth=True, **kw)


class RoundedSelect(tk.Canvas):
    """Drop-down selector with rounded corners (field and list). Works like a read-only Combobox."""
    BORDER = "#adb5bd"
    BORDER_HOVER = "#6b7280"
    FILL = "#ffffff"
    TEXT = "#111827"
    HILITE = "#e8f0fe"
    ROW_H = 32
    TRANSPARENT = "#010203"

    def __init__(self, master, command=None, on_open=None, height=36, width=300):
        bg = master.winfo_toplevel().cget("bg")
        super().__init__(master, width=width, height=height, bg=bg, highlightthickness=0, bd=0, cursor="hand2")
        self.h = height
        self.values = []
        self.index = 0
        self.command = command
        self.on_open = on_open
        self.hover = False
        self._popup = None
        self._pop_canvas = None
        self._pop_hover = None
        self.bind("<Configure>", lambda e: self.draw())
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.bind("<Button-1>", self._toggle)
        self.winfo_toplevel().bind("<Button-1>", self._on_root_click, add="+")

    def set_values(self, values):
        self.values = list(values)
        if self.index >= len(self.values):
            self.index = 0
        self.draw()

    def current(self, idx=None):
        if idx is None:
            return self.index if self.values else -1
        self.index = idx
        self.draw()

    def _set_hover(self, flag):
        self.hover = flag
        self.draw()

    def _fit(self, text, max_w):
        fnt = tkfont.nametofont("TkDefaultFont")
        if fnt.measure(text) <= max_w:
            return text
        while text and fnt.measure(text + "…") > max_w:
            text = text[:-1]
        return text + "…"

    def draw(self):
        w = max(self.winfo_width(), 60)
        h = self.h
        self.delete("all")
        border = self.BORDER_HOVER if (self.hover or self._popup is not None) else self.BORDER
        round_rect(self, 1, 1, w - 2, h - 2, 10, fill=self.FILL, outline=border, width=1)
        text = self.values[self.index] if self.values and 0 <= self.index < len(self.values) else ""
        self.create_text(14, h / 2, text=self._fit(text, w - 56), anchor="w", fill=self.TEXT, font="TkDefaultFont")
        cx, cy = w - 22, h / 2
        self.create_line(cx - 5, cy - 2.5, cx, cy + 2.5, cx + 5, cy - 2.5, fill="#6b7280", width=1.8,
                         capstyle="round", joinstyle="round")

    def _toggle(self, _e=None):
        if self._popup is not None:
            self._close()
        else:
            self._open()

    def _on_root_click(self, e):
        if self._popup is not None and e.widget is not self:
            self._close()

    def _open(self):
        if self.on_open:
            self.on_open()
        if not self.values:
            return
        w = self.winfo_width()
        pad = 6
        height = len(self.values) * self.ROW_H + pad * 2
        pop = tk.Toplevel(self)
        pop.wm_overrideredirect(True)
        pop.configure(bg=self.TRANSPARENT)
        try:
            pop.wm_attributes("-transparentcolor", self.TRANSPARENT)
            pop.wm_attributes("-topmost", True)
        except Exception:
            pass
        c = tk.Canvas(pop, width=w, height=height, bg=self.TRANSPARENT, highlightthickness=0, bd=0, cursor="hand2")
        c.pack()
        pop.wm_geometry("+%d+%d" % (self.winfo_rootx(), self.winfo_rooty() + self.winfo_height() + 2))
        self._popup, self._pop_canvas, self._pop_hover = pop, c, self.index
        c.bind("<Motion>", self._on_motion)
        c.bind("<Leave>", lambda e: self._set_pop_hover(None))
        c.bind("<Button-1>", self._on_pick)
        pop.bind("<Escape>", lambda e: self._close())
        pop.focus_force()
        pop.after(200, lambda: pop.bind("<FocusOut>", lambda e: self._close()))
        self._draw_popup()
        self.draw()

    def _row_at(self, y):
        i = int((y - 6) // self.ROW_H)
        return i if 0 <= i < len(self.values) else None

    def _on_motion(self, e):
        self._set_pop_hover(self._row_at(e.y))

    def _set_pop_hover(self, i):
        if self._popup is not None and i != self._pop_hover:
            self._pop_hover = i
            self._draw_popup()

    def _draw_popup(self):
        c = self._pop_canvas
        w = int(c["width"])
        h = int(c["height"])
        c.delete("all")
        round_rect(c, 1, 1, w - 2, h - 2, 10, fill=self.FILL, outline=self.BORDER, width=1)
        for i, val in enumerate(self.values):
            y0 = 6 + i * self.ROW_H
            if i == self._pop_hover:
                round_rect(c, 6, y0, w - 7, y0 + self.ROW_H - 2, 8, fill=self.HILITE, outline=self.HILITE)
            c.create_text(16, y0 + self.ROW_H / 2 - 1, text=self._fit(val, w - 40), anchor="w",
                          fill="#2563eb" if i == self.index else self.TEXT, font="TkDefaultFont")

    def _on_pick(self, e):
        i = self._row_at(e.y)
        if i is None:
            return
        self.index = i
        self._close()
        if self.command:
            self.command()

    def _close(self):
        pop, self._popup = self._popup, None
        self._pop_canvas = None
        if pop is not None:
            try:
                pop.destroy()
            except Exception:
                pass
        self.draw()


class KeyField(tk.Canvas):
    """Rounded, clickable box that shows the talk key. Click it, then press the key you want."""
    BORDER = "#adb5bd"
    BORDER_HOVER = "#6b7280"
    ACCENT = "#2563eb"

    def __init__(self, master, command, height=36, width=300):
        bg = master.winfo_toplevel().cget("bg")
        super().__init__(master, width=width, height=height, bg=bg, highlightthickness=0, bd=0, cursor="hand2")
        self.h = height
        self.command = command
        self.text = ""
        self.capturing = False
        self.hover = False
        self.bold = tkfont.nametofont("TkDefaultFont").copy()
        self.bold.configure(weight="bold")
        self.bind("<Configure>", lambda e: self.draw())
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.bind("<ButtonRelease-1>", self._click)  

    def _set_hover(self, flag):
        self.hover = flag
        self.draw()

    def _click(self, e):
        if 0 <= e.x <= self.winfo_width() and 0 <= e.y <= self.h:
            self.command()

    def set_text(self, text):
        self.text = text
        self.draw()

    def set_capturing(self, flag):
        self.capturing = flag
        self.draw()

    def draw(self):
        w = max(self.winfo_width(), 60)
        h = self.h
        self.delete("all")
        if self.capturing:
            round_rect(self, 1, 1, w - 2, h - 2, 10, fill="#f5f9ff", outline=self.ACCENT, width=2)
            self.create_text(14, h / 2, text="กดปุ่มที่ต้องการ...", anchor="w", fill=self.ACCENT, font=self.bold)
            self.create_text(w - 14, h / 2, text="กดซ้ำที่ช่อง/Esc = ยกเลิก", anchor="e", fill="#9ca3af",
                             font="TkDefaultFont")
        else:
            border = self.BORDER_HOVER if self.hover else self.BORDER
            round_rect(self, 1, 1, w - 2, h - 2, 10, fill="#ffffff", outline=border, width=1)
            self.create_text(14, h / 2, text=self.text, anchor="w", fill="#111827", font=self.bold)
            self.create_text(w - 14, h / 2, text="คลิกเพื่อเปลี่ยนปุ่ม", anchor="e", fill="#9ca3af",
                             font="TkDefaultFont")


class VBButton(IconButton):
    """VB-Cable button: download-arrow icon = install, trash icon = uninstall."""

    def __init__(self, master, command, size=38):
        self.mode = "install"
        self.enabled = True
        super().__init__(master, command, size)
        self.set_mode("install")

    def set_mode(self, mode):
        self.mode = mode
        self.tip = "ถอนการติดตั้ง VB-Cable" if mode == "uninstall" else "ติดตั้ง VB-Cable"
        self.draw()

    def set_enabled(self, flag):
        self.enabled = flag
        self.config(cursor="hand2" if flag else "arrow")
        if not flag:
            self._hide_tip()
        self.draw()

    def _click(self, _e=None):
        if self.enabled:
            self.command()

    def _enter(self, e):
        if self.enabled:
            super()._enter(e)

    def draw(self):
        self.delete("all")
        k = self.size / 24.0
        w = round(1.5 * k, 1)
        col = self.BASE
        if not self.enabled:
            col = "#c3c8d0"
        elif self.hover:
            col = self.OFF_HOVER if self.mode == "uninstall" else self.ON_HOVER

        def pts(*v):
            return [x * k for x in v]

        ln = dict(fill=col, width=w, capstyle="round", joinstyle="round")
        if self.mode == "install":  
            r = 3.5
            ar = dict(style="arc", outline=col, width=w)
            self.create_line(*pts(22, 12, 22, 22 - r), **ln)
            self.create_arc(*pts(22 - 2 * r, 22 - 2 * r, 22, 22), start=-90, extent=90, **ar)
            self.create_line(*pts(22 - r, 22, 2 + r, 22), **ln)
            self.create_arc(*pts(2, 22 - 2 * r, 2 + 2 * r, 22), start=180, extent=90, **ar)
            self.create_line(*pts(2, 22 - r, 2, 2 + r), **ln)
            self.create_arc(*pts(2, 2, 2 + 2 * r, 2 + 2 * r), start=90, extent=90, **ar)
            self.create_line(*pts(2 + r, 2, 22 - r, 2), **ln)
            self.create_arc(*pts(22 - 2 * r, 2, 22, 2 + 2 * r), start=0, extent=90, **ar)
            self.create_line(*pts(22, 2 + r, 22, 8), **ln)
            self.create_line(*pts(12, 7, 12, 14), **ln)
            self.create_line(*pts(12, 14, 15, 11), **ln)
            self.create_line(*pts(12, 14, 9, 11), **ln)
            self.create_line(*pts(8, 17, 16, 17), **ln)
        else:  
            self.create_arc(*pts(9, 1, 15, 7), start=0, extent=180, style="arc", outline=col, width=w)
            self.create_line(*pts(3.5, 6, 20.5, 6), **ln)
            self.create_line(*pts(18.833, 8.5, 18.373, 15.4), **ln)
            self.create_line(*pts(18.373, 15.4, 18.1, 18.3, 17.243, 20.19, 15.2, 21, 12.387, 21),
                             smooth=True, **ln)
            self.create_line(*pts(12.387, 21, 11.613, 21), **ln)
            self.create_line(*pts(11.613, 21, 8.8, 21, 6.757, 20.19, 5.9, 18.3, 5.627, 15.4),
                             smooth=True, **ln)
            self.create_line(*pts(5.627, 15.4, 5.167, 8.5), **ln)
            self.create_line(*pts(9.5, 11, 10, 16), **ln)
            self.create_line(*pts(14.5, 11, 14, 16), **ln)


class HelpButton(IconButton):
    """Speech-bubble-with-exclamation icon. Opens the usage window."""
    HOVER = "#2563eb"

    def __init__(self, master, command, size=38):
        super().__init__(master, command, size)
        self.tip = "วิธีใช้งาน"

    def set_active(self, active):
        pass

    def draw(self):
        self.delete("all")
        k = self.size / 24.0
        w = round(1.5 * k, 1)
        col = self.HOVER if self.hover else self.BASE
        r = 4.5

        def P(v):
            return v * k

        ln = dict(fill=col, width=w, capstyle="round")
        ar = dict(style="arc", outline=col, width=w)
        self.create_line(P(3 + r), P(3), P(21 - r), P(3), **ln)
        self.create_arc(P(21 - 2 * r), P(3), P(21), P(3 + 2 * r), start=0, extent=90, **ar)
        self.create_line(P(21), P(3 + r), P(21), P(18 - r), **ln)
        self.create_arc(P(21 - 2 * r), P(18 - 2 * r), P(21), P(18), start=-90, extent=90, **ar)
        self.create_line(P(21 - r), P(18), P(16), P(18), P(14.1), P(19.2), P(12), P(21.6),
                         P(9.9), P(19.2), P(8), P(18), P(3 + r), P(18), joinstyle="round", **ln)
        self.create_arc(P(3), P(18 - 2 * r), P(3 + 2 * r), P(18), start=180, extent=90, **ar)
        self.create_line(P(3), P(18 - r), P(3), P(3 + r), **ln)
        self.create_arc(P(3), P(3), P(3 + 2 * r), P(3 + 2 * r), start=90, extent=90, **ar)
        self.create_line(P(12), P(7), P(12), P(10.5), **ln)   # "!" stem
        self.create_line(P(12), P(14), P(12), P(14.2), **ln)  # "!" dot


class App:
    def __init__(self, root):
        self.root = root
        root.title(APP_NAME)
        try:
            base = getattr(sys, "_MEIPASS", APP_DIR)
            root.iconbitmap(os.path.join(base, ICON_FILE))
        except Exception:
            pass
        families = set(tkfont.families())
        want = FONT_NAME or auto_font_name(getattr(sys, "_MEIPASS", APP_DIR))
        self.font = want if want in families else (FONT_FALLBACK if FONT_FALLBACK in families else "Segoe UI")
        for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont"):
            tkfont.nametofont(name).configure(family=self.font, size=FONT_SIZE)
        ttk.Style().configure(".", font=(self.font, FONT_SIZE))
        root.option_add("*TCombobox*Listbox.font", (self.font, FONT_SIZE))
        root.minsize(380, 0)
        root.resizable(False, False)

        self.cfg = dict(DEFAULT_CONFIG)
        try:
            with open(CONFIG_PATH, encoding="utf-8") as f:
                self.cfg.update(json.load(f))
        except Exception:
            pass
        if self.cfg.get("scope") not in ("virtual", "all"):
            self.cfg["scope"] = "virtual"

        self.enabled = False
        self.capturing = False
        self.held = False
        self.talking = False
        self.mic_id = None      
        self.devices = []       
        self.active = None      
        self.bridge = None
        self.bridge_error = ""
        self.q = queue.Queue()
        self.ui_q = queue.Queue()  

        self.mode_var = tk.StringVar(value=self.cfg["mode"])
        self.beep_var = tk.BooleanVar(value=self.cfg["beep"])
        self.scope_var = tk.StringVar(value=self.cfg["scope"])
        self.mode_var.trace_add("write", lambda *a: self.save())
        self.beep_var.trace_add("write", lambda *a: self.save())
        self.scope_var.trace_add("write", lambda *a: self.on_settings_change())

        pad = {"padx": 12, "pady": 4}
        top = tk.Frame(root)
        self.top = top
        top.pack(fill="x", padx=14, pady=(12, 6))
        self.status = StatusView(top, (self.font, TITLE_SIZE, "bold"))
        self.status.set_state(False)
        self.status.pack(side="left")
        self.help_btn = HelpButton(top, command=self.show_help)
        self.help_btn.pack(side="right")
        self.bell_btn = BellButton(top, command=self.toggle_beep)
        self.bell_btn.pack(side="right", padx=(0, 4))
        self.bell_btn.set_active(self.beep_var.get())
        self.toggle_btn = IconButton(top, command=self.toggle_enabled)
        self.toggle_btn.pack(side="right", padx=(0, 4))
        self.info = tk.Label(root, text="", fg="gray", wraplength=360, justify="left", anchor="w",
                             font=(self.font, max(FONT_SIZE - 1, 8)))

        sf = ttk.LabelFrame(root, text="รูปแบบการคุมเสียง")
        sf.pack(fill="x", **pad)
        ttk.Radiobutton(sf, text="ไมค์เสมือน VB-Cable (ไมค์จริงใช้ปกติ)", variable=self.scope_var,
                        value="virtual").pack(anchor="w", padx=8, pady=(2, 0))
        ttk.Radiobutton(sf, text="ทั้งเครื่อง (ทุกแอปโดน mute)", variable=self.scope_var,
                        value="all").pack(anchor="w", padx=8, pady=(0, 4))

        micf = ttk.LabelFrame(root, text="เลือกไมโครโฟนของคุณ")
        micf.pack(fill="x", **pad)
        self.mic_combo = RoundedSelect(micf, command=self.on_mic_change, on_open=self.refresh_mics)
        self.mic_combo.pack(fill="x", expand=True, padx=8, pady=8)
        self.reload_devices()

        keyf = ttk.LabelFrame(root, text="ตั้งค่าปุ่มที่ต้องการกดพูด")
        keyf.pack(fill="x", **pad)
        self.key_field = KeyField(keyf, command=self.on_key_field_click)
        self.key_field.pack(fill="x", expand=True, padx=8, pady=8)
        self.key_field.set_text(pretty(self.cfg["hotkey"]))

        bot = ttk.Frame(root)
        bot.pack(fill="x", padx=12, pady=(4, 14))
        mf = ttk.LabelFrame(bot, text="โหมด")
        mf.pack(side="left", fill="both", expand=True)
        ttk.Radiobutton(mf, text="กดค้างเพื่อพูด (Hold)", variable=self.mode_var, value="hold").pack(anchor="w", padx=8)
        ttk.Radiobutton(mf, text="กดครั้งเดียวเปิด/ปิด (Toggle)", variable=self.mode_var, value="toggle").pack(anchor="w", padx=8)

        vbf = ttk.LabelFrame(bot, text="VB-Cable")
        vbf.pack(side="right", fill="y", padx=(8, 0))
        vb_inner = ttk.Frame(vbf)
        vb_inner.pack(expand=True, padx=10, pady=4)
        self.vb_btn = VBButton(vb_inner, command=lambda: self.vbcable_action(self.vb_btn.mode))
        self.vb_btn.pack(side="left")
        self.vb_label = tk.Label(vb_inner, text="ติดตั้ง", fg="#374151", cursor="hand2")
        self.vb_label.pack(side="left", padx=(6, 0))
        self.vb_label.bind("<Button-1>", lambda e: self.vb_btn._click())
        self.update_vb_buttons()


        unmute_all_capture_sessions()  
        if self.cfg.get("scope") == "all":
            set_mic_mute(False, self.mic_id)  

        self.kl = keyboard.Listener(on_press=self.on_key_press, on_release=self.on_key_release)
        self.ml = mouse.Listener(on_click=self.on_click)
        self.kl.start()
        self.ml.start()

        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.poll()

    def toggle_beep(self):
        self.beep_var.set(not self.beep_var.get())
        self.bell_btn.set_active(self.beep_var.get())

    def show_help(self):
        win = getattr(self, "help_win", None)
        try:
            if win is not None and win.winfo_exists():
                win.lift()
                win.focus_force()
                return
        except Exception:
            pass
        win = tk.Toplevel(self.root)
        self.help_win = win
        win.title(HELP_TITLE)
        win.resizable(False, False)
        win.transient(self.root)
        try:
            win.iconbitmap(os.path.join(getattr(sys, "_MEIPASS", APP_DIR), ICON_FILE))
        except Exception:
            pass
        tk.Label(win, text=HELP_TITLE, font=(self.font, FONT_SIZE + 2, "bold"), anchor="w").pack(
            fill="x", padx=18, pady=(16, 6))
        tk.Label(win, text=HELP_TEXT, justify="left", anchor="w", wraplength=360).pack(
            fill="x", padx=18, pady=(0, 12))
        if HELP_CREDIT:
            ttk.Separator(win).pack(fill="x", padx=18, pady=(0, 8))
            tk.Label(win, text="— " + HELP_CREDIT, fg="#6b7280", anchor="e",
                     font=(self.font, max(FONT_SIZE - 1, 8))).pack(fill="x", padx=18, pady=(0, 12))
        ttk.Button(win, text="ปิด", command=win.destroy).pack(pady=(0, 16))
        win.update_idletasks()
        x = self.root.winfo_rootx() + 30
        y = self.root.winfo_rooty() + 60
        win.geometry("+%d+%d" % (x, y))

    def update_vb_buttons(self):
        """Install icon when VB-Cable is missing, uninstall icon when it is installed."""
        if sd is not None and self.bridge is None:
            refresh_portaudio()
        present = sd is not None and find_cable_output() is not None
        self.vb_btn.set_mode("uninstall" if present else "install")
        self.vb_label.config(text="ถอนติดตั้ง" if present else "ติดตั้ง")

    def show_msg(self, text, color="gray"):
        self.set_info(text, color)

    def vbcable_action(self, action):
        present = sd is not None and find_cable_output() is not None
        if action == "install" and present:
            self.show_msg("มี VB-Cable ติดตั้งอยู่แล้ว (ถ้าเพิ่งติดตั้งให้รีสตาร์ตเครื่องก่อน)")
            return
        if action == "uninstall":
            if sd is not None and not present:
                self.show_msg("ไม่พบ VB-Cable ในเครื่อง")
                return
            if self.enabled:
                self.toggle_enabled()  
        self.vb_btn.set_enabled(False)
        self.show_msg("กำลังดาวน์โหลดตัวติดตั้งจาก vb-audio.com ...")
        threading.Thread(target=lambda: self.ui_q.put(("vbcable", (download_vbcable(), action))),
                         daemon=True).start()

    def on_vbcable_downloaded(self, result):
        exe, action = result
        self.vb_btn.set_enabled(True)
        self.update_vb_buttons()
        if not exe:
            webbrowser.open(VBCABLE_URL)
            self.show_msg("ดาวน์โหลดอัตโนมัติไม่สำเร็จ เปิดหน้าเว็บ VB-Cable ให้แล้ว โหลดและติดตั้งเองได้เลย", "#d97706")
            return
        try:
            rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, None, os.path.dirname(exe), 1)
        except Exception:
            rc = 0
        if rc > 32:
            if action == "uninstall":
                self.show_msg("เปิดตัวติดตั้งแล้ว กด Remove Driver (ตัวติดตั้งจะเสนอถอนให้เมื่อมีไดรเวอร์อยู่แล้ว) จากนั้นรีสตาร์ตเครื่อง")
            else:
                self.show_msg("เปิดตัวติดตั้งแล้ว กด Install Driver (และ Install ถ้า Windows ถาม) จากนั้นรีสตาร์ตเครื่อง")
        else:
            self.show_msg("ไม่ได้อนุญาตสิทธิ์ admin หรือเปิดตัวติดตั้งไม่ได้ ลองกดอีกครั้ง", "#d97706")

    def save(self):
        self.cfg["mode"] = self.mode_var.get()
        self.cfg["beep"] = self.beep_var.get()
        self.cfg["scope"] = self.scope_var.get()
        try:
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(self.cfg, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def current_target(self):
        return (self.scope_var.get(), self.mic_id)

    def start_bridge(self, mic_id):
        self.stop_bridge()
        self.bridge_error = ""
        if sd is not None:
            refresh_portaudio()
        if sd is None:
            self.bridge_error = "โหลดระบบเสียง (sounddevice) ไม่ได้"
            return
        try:
            out_idx = find_cable_output()
            if out_idx is None:
                self.bridge_error = "ไม่พบ VB-Cable (CABLE Input) กดปุ่มโหลดแล้วติดตั้งก่อน จากนั้นเปิดโปรแกรมใหม่"
                return
            name = next((n for i, n in self.devices if i == mic_id), None) if mic_id else None
            in_idx = find_input(name)
            if in_idx is None:
                self.bridge_error = "ไม่พบไมค์จริงที่เลือก (กดรีเฟรช)"
                return
            self.bridge = Bridge(in_idx, out_idx)
        except Exception as e:
            self.bridge = None
            self.bridge_error = "เปิดสตรีมเสียงไม่ได้: %s" % e

    def stop_bridge(self):
        if self.bridge is not None:
            self.bridge.stop()
            self.bridge = None

    def release_active(self):
        """Give the mic its sound back / stop the bridge."""
        if self.active is None:
            return
        scope, mic = self.active
        if scope == "virtual":
            self.stop_bridge()
        else:
            set_mic_mute(False, mic)
        self.active = None

    def engage(self):
        """(Re)start controlling with the current settings, muted."""
        self.release_active()
        self.active = self.current_target()
        self.held = False
        if self.active[0] == "virtual":
            self.start_bridge(self.active[1])
        self.set_talk(False, beep=False)

    def on_settings_change(self):
        self.save()
        if self.enabled and self.current_target() != self.active:
            self.engage()

    def reload_devices(self):
        self.devices = [(None, DEFAULT_MIC_LABEL)] + list_mics()
        self.mic_combo.set_values([name for _, name in self.devices])
        saved = self.cfg.get("mic_id")
        idx = 0
        for i, (dev_id, _) in enumerate(self.devices):
            if dev_id is not None and dev_id == saved:
                idx = i
                break
        self.mic_id = self.devices[idx][0]
        self.mic_combo.current(idx)
        if hasattr(self, "vb_btn"):
            self.update_vb_buttons()
        if self.enabled:
            self.on_settings_change()

    def refresh_mics(self):
        """Re-read the microphone list each time the drop-down is opened (e.g. a mic was plugged in)."""
        old = self.mic_id
        self.devices = [(None, DEFAULT_MIC_LABEL)] + list_mics()
        self.mic_combo.set_values([name for _, name in self.devices])
        idx = next((i for i, (dev_id, _) in enumerate(self.devices) if dev_id == old), 0)
        self.mic_combo.current(idx)
        self.mic_id = self.devices[idx][0]
        if self.mic_id != old and self.enabled:
            self.on_settings_change()

    def on_mic_change(self, event=None):
        idx = self.mic_combo.current()
        if idx < 0 or idx >= len(self.devices):
            return
        self.mic_id = self.devices[idx][0]
        self.cfg["mic_id"] = self.mic_id
        self.on_settings_change()

    def toggle_enabled(self):
        self.enabled = not self.enabled
        self.held = False
        if self.enabled:
            self.talking = False
            self.engage()
            self.toggle_btn.set_active(True)
            self.status.set_enabled(True)
        else:
            self.release_active()
            self.talking = False
            self.toggle_btn.set_active(False)
            self.status.set_enabled(False)
            self.status.set_state(False)
            self.update_info()

    def on_key_field_click(self):
        if self.capturing:
            self.cancel_capture()
        else:
            self.start_capture()

    def start_capture(self):
        self.capturing = True
        self.key_field.set_capturing(True)

    def cancel_capture(self):
        self.capturing = False
        self.key_field.set_capturing(False)

    def finish_capture(self, kid):
        self.cfg["hotkey"] = kid
        self.save()
        self.key_field.set_text(pretty(kid))
        self.capturing = False
        self.key_field.set_capturing(False)

    def apply_mute(self, mute):
        if self.active is None:
            return False
        scope, mic = self.active
        if scope == "virtual":
            if self.bridge is None:
                return False
            self.bridge.open = not mute
            return True
        return set_mic_mute(mute, mic)

    def set_info(self, text="", fg="gray"):
        """Small message line under the top row. Hidden when there is nothing to say (errors / installer messages only)."""
        self.info.config(text=text, fg=fg)
        if text:
            self.info.pack(fill="x", padx=14, pady=(0, 6), after=self.top)
        else:
            self.info.pack_forget()

    def update_info(self):
        if self.enabled and self.active is not None and self.active[0] == "virtual" and self.bridge_error:
            self.set_info(self.bridge_error, "#dc2626")
        else:
            self.set_info("")

    def set_talk(self, talk, beep=True):
        ok = self.apply_mute(not talk)
        self.talking = talk
        if beep and self.beep_var.get():
            winsound.Beep(1000 if talk else 600, 60)
        if not ok:
            self.status.set_state(False)
        elif talk:
            self.status.set_state(True)
        else:
            self.status.set_state(False)
        self.update_info()

    def on_key_press(self, k):
        self.q.put(("down", key_id(k)))

    def on_key_release(self, k):
        self.q.put(("up", key_id(k)))

    def on_click(self, x, y, button, pressed):
        self.q.put(("down" if pressed else "up", mouse_id(button)))

    def poll(self):
        try:
            try:
                while True:
                    kind, val = self.ui_q.get_nowait()
                    if kind == "vbcable":
                        self.on_vbcable_downloaded(val)
            except queue.Empty:
                pass
            try:
                while True:
                    kind, kid = self.q.get_nowait()
                    if kid is None:
                        continue
                    try:
                        self.handle(kind, kid)
                    except Exception:
                        pass  
            except queue.Empty:
                pass
        finally:
            self.root.after(15, self.poll)

    def handle(self, kind, kid):
        if self.capturing:
            if kind == "down":
                if kid == "key:esc":
                    self.cancel_capture()
                elif kid != "mouse:left":  
                    self.finish_capture(kid)
            return
        if not self.enabled or kid != self.cfg["hotkey"]:
            return
        if kind == "down":
            if self.held:
                return  
            self.held = True
            if self.mode_var.get() == "hold":
                self.set_talk(True)
            else:
                self.set_talk(not self.talking)
        else:
            self.held = False
            if self.mode_var.get() == "hold":
                self.set_talk(False)

    def on_close(self):
        self.release_active()  
        self.kl.stop()
        self.ml.stop()
        self.root.destroy()


if __name__ == "__main__":
    load_private_fonts(getattr(sys, "_MEIPASS", APP_DIR))
    root = tk.Tk()
    App(root)
    root.mainloop()