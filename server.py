"""
Studio One Rack Remote - Universal 32-Channel DAW Bridge Server
Supports PreSonus Studio One 6 / 7 / 8 and Fender Studio Pro on Windows.

Features:
- Pure Python 3.8+ standard library (zero third-party pip deps for the server)
- Direct native virtual MIDI bridge via loopMIDI (teVirtualMIDI64.dll)
- 32-channel bidirectional MIDI + UTF-16 SysEx track/send name sync
- Smart Track Auto-Classification (Vocal / Accompaniment / FX-Bus) + Manual Show/Hide + Custom Inner-Audio Send Binding
- Real-time Server-Sent Events (SSE) push to LAN Web/iPad console and Windows Game Overlay Bar
"""

import ctypes
from ctypes import wintypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import queue
import socket
import sys
import threading
import time
import urllib.parse

# =============================================================================
# Constants & Configuration
# =============================================================================
CHANNEL_COUNT = 32
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.join(BASE_DIR, "web")
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
EXAMPLE_CONFIG_PATH = os.path.join(BASE_DIR, "config.example.json")
LOG_PATH = os.path.join(BASE_DIR, "server.log")

# Support silent pythonw.exe execution where stdout/stderr may be None
if sys.stdout is None or sys.stderr is None:
    try:
        _log_file = open(LOG_PATH, "a", encoding="utf-8", buffering=1)
        if sys.stdout is None:
            sys.stdout = _log_file
        if sys.stderr is None:
            sys.stderr = _log_file
    except Exception:
        pass

DEFAULT_CONFIG = {
    "port": 8765,
    "midi_port_name": "StudioOneRackRemote",
    "exclusive_mode": True,
    "invert_send_mute": False,
    "others_channel": None,      # None = smart auto-detect
    "others_send_slot": None,    # None = smart auto-detect (0 or 1)
    "accompaniment_keywords": [
        "伴奏", "音乐", "BGM", "Music", "Backing", "PC", "桌面", "系统", "内放", "Loopback"
    ],
    "others_send_keywords": [
        "别人", "内放", "听众", "直播", "游戏", "语音", "OBS", "YY", "KOOK", "Discord", "Others", "Stream"
    ],
    "fx_exclude_keywords": [
        "伴奏", "音乐", "BGM", "Music", "混响", "Reverb", "Verb", "Delay", "延迟",
        "监听", "Cue", "别人", "主输出", "总线", "母带", "Master", "Main", "Bus",
        "编组", "FX", "Aux", "Return", "Sub", "Sidechain"
    ],
    "hidden_channels": [],       # Manually hidden channel indices
    "force_show_channels": [],   # Manually forced-visible channel indices (overrides FX exclusion)
}

# Demo placeholder tracks shown ONLY before Studio One / Fender Studio Pro syncs
DEMO_PLACEHOLDER_CHANNELS = [
    {"name": "伴奏", "monitor": True, "send0_name": "别人", "send0_mute": True},
    {"name": "聊天", "monitor": True, "send0_name": "", "send0_mute": False},
    {"name": "唱歌", "monitor": False, "send0_name": "混响", "send0_mute": False},
    {"name": "电音", "monitor": False, "send0_name": "", "send0_mute": False},
    {"name": "FX 混响", "monitor": False, "send0_name": "", "send0_mute": False},
]


def load_config():
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    if not os.path.exists(CONFIG_PATH) and os.path.exists(EXAMPLE_CONFIG_PATH):
        try:
            with open(EXAMPLE_CONFIG_PATH, "r", encoding="utf-8") as f:
                cfg.update(json.load(f))
            save_config(cfg)
            return cfg
        except Exception:
            pass
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    cfg.update(data)
        except Exception:
            pass
    return cfg


def save_config(cfg):
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"[WARN] Failed to save config: {e}")


def get_lan_ips():
    """Return likely LAN IPv4 addresses, preferring private 192.168 / 10 / 172 ranges."""
    candidates = []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        if ip and not ip.startswith("127.") and not ip.startswith("198.18."):
            candidates.append(ip)
    except Exception:
        pass

    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ip = info[4][0]
            if ip.startswith("127.") or ip.startswith("169.254.") or ip.startswith("198.18."):
                continue
            if ip not in candidates:
                candidates.append(ip)
    except Exception:
        pass

    def priority(ip):
        if ip.startswith("192.168."):
            return 0
        if ip.startswith("10."):
            return 1
        if ip.startswith("172."):
            return 2
        return 3

    candidates.sort(key=priority)
    return candidates or ["127.0.0.1"]


# =============================================================================
# Virtual MIDI Bridge via teVirtualMIDI64.dll (installed by loopMIDI)
# =============================================================================
TE_VM_FLAGS_PARSE_RX = 1
SYSEX_HEADER = bytes([0xF0, 0x7D, 0x52, 0x50])


class StudioOneState:
    def __init__(self):
        self.lock = threading.RLock()
        self.config = load_config()
        self.connected = False
        self.last_rx_ts = 0.0
        self.synced_from_s1 = False
        self.channels = []
        for i in range(CHANNEL_COUNT):
            d = DEMO_PLACEHOLDER_CHANNELS[i] if i < len(DEMO_PLACEHOLDER_CHANNELS) else {}
            self.channels.append({
                "index": i,
                "name": d.get("name", ""),
                "monitor": bool(d.get("monitor", False)),
                "mute": False,
                "volume": 96,  # Studio One 0 dB unity gain = CC 96
                "send0_name": d.get("send0_name", ""),
                "send0_mute": bool(d.get("send0_mute", False)),
                "send0_level": 96,
                "send1_name": "",
                "send1_mute": False,
                "send1_level": 96,
                "has_live_name": False,
            })
        self.listeners = set()
        self.midi = None

    def attach_midi(self, midi_bridge):
        self.midi = midi_bridge

    def add_listener(self):
        q = queue.Queue(maxsize=64)
        with self.lock:
            self.listeners.add(q)
        return q

    def remove_listener(self, q):
        with self.lock:
            self.listeners.discard(q)

    def broadcast(self):
        snap = self.get_snapshot()
        payload = f"data: {json.dumps(snap, ensure_ascii=False)}\n\n".encode("utf-8")
        with self.lock:
            dead = []
            for q in self.listeners:
                try:
                    q.put_nowait(payload)
                except queue.Full:
                    try:
                        q.get_nowait()
                        q.put_nowait(payload)
                    except Exception:
                        dead.append(q)
            for q in dead:
                self.listeners.discard(q)

    # --- Smart Track Recognition ---
    def _matches_any(self, text: str, keywords: list) -> bool:
        t = (text or "").strip().lower()
        if not t:
            return False
        return any(k.strip().lower() in t for k in keywords if k and k.strip())

    def _find_others_target(self):
        """Return (ch_index, send_slot, is_manual) for the Inner-Audio ('内放/别人') Send."""
        manual_ch = self.config.get("others_channel")
        manual_slot = self.config.get("others_send_slot")
        if isinstance(manual_ch, int) and 0 <= manual_ch < CHANNEL_COUNT:
            slot = 1 if manual_slot == 1 else 0
            return manual_ch, slot, True

        acc_kws = self.config.get("accompaniment_keywords", DEFAULT_CONFIG["accompaniment_keywords"])
        send_kws = self.config.get("others_send_keywords", DEFAULT_CONFIG["others_send_keywords"])

        # 1. Exact match: Accompaniment track + Inner-audio send
        for ch in self.channels:
            if self._matches_any(ch["name"], acc_kws):
                if self._matches_any(ch["send0_name"], send_kws):
                    return ch["index"], 0, False
                if self._matches_any(ch["send1_name"], send_kws):
                    return ch["index"], 1, False
                return ch["index"], 0, False

        # 2. Any track having a send matching inner-audio keywords
        for ch in self.channels:
            if self._matches_any(ch["send0_name"], send_kws):
                return ch["index"], 0, False
            if self._matches_any(ch["send1_name"], send_kws):
                return ch["index"], 1, False

        # 3. Fallback: Track 1 (index 0), Send Slot 0
        return 0, 0, False

    def _classify_channel(self, ch: dict, acc_ch: int) -> str:
        """Smartly classify channel into 'accompaniment', 'fx', 'vocal', or 'empty'."""
        name = ch["name"].strip()
        if not name:
            return "empty"
        if ch["index"] == acc_ch:
            return "accompaniment"
        acc_kws = self.config.get("accompaniment_keywords", DEFAULT_CONFIG["accompaniment_keywords"])
        fx_kws = self.config.get("fx_exclude_keywords", DEFAULT_CONFIG["fx_exclude_keywords"])
        if self._matches_any(name, acc_kws):
            return "accompaniment"
        if self._matches_any(name, fx_kws):
            return "fx"
        return "vocal"

    def _get_vocal_indices(self):
        acc_ch, _, _ = self._find_others_target()
        hidden = set(self.config.get("hidden_channels", []))
        force_show = set(self.config.get("force_show_channels", []))
        result = []
        for ch in self.channels:
            idx = ch["index"]
            name = ch["name"].strip()
            if not name or idx == acc_ch or idx in hidden:
                continue
            role = self._classify_channel(ch, acc_ch)
            if idx in force_show or role == "vocal":
                result.append(idx)
        return result

    def _is_others_hear_enabled(self, ch_idx: int, slot: int) -> bool:
        ch = self.channels[ch_idx]
        raw_mute = ch["send0_mute"] if slot == 0 else ch["send1_mute"]
        # Studio One sendMute=True (127) -> muted (OFF); sendMute=False (0) -> unmuted (ON)
        enabled = not raw_mute
        if self.config.get("invert_send_mute", False):
            enabled = not enabled
        return enabled

    def smart_detect_reset(self):
        """Reset manual track overrides and let the smart classifier auto-detect all tracks."""
        with self.lock:
            self.config["hidden_channels"] = []
            self.config["force_show_channels"] = []
            self.config["others_channel"] = None
            self.config["others_send_slot"] = None
            save_config(self.config)
        self.broadcast()

    def get_snapshot(self):
        with self.lock:
            acc_ch, send_slot, is_manual_others = self._find_others_target()
            vocal_indices = self._get_vocal_indices()
            vocal_set = set(vocal_indices)
            others_hear = self._is_others_hear_enabled(acc_ch, send_slot)

            enriched_all = []
            active_channels = []
            for ch in self.channels:
                role = self._classify_channel(ch, acc_ch)
                item = dict(ch)
                item["role"] = role
                item["visible_in_vocals"] = ch["index"] in vocal_set
                enriched_all.append(item)
                if ch["name"].strip():
                    active_channels.append(item)

            target_ch = self.channels[acc_ch]
            send_name = (
                target_ch["send0_name"] if send_slot == 0 else target_ch["send1_name"]
            ) or f"Send {send_slot + 1}"
            send_level = target_ch["send0_level"] if send_slot == 0 else target_ch["send1_level"]

            return {
                "connected": self.connected,
                "synced_from_s1": self.synced_from_s1,
                "midi_ready": self.midi is not None and self.midi.is_open,
                "midi_port_name": self.config.get("midi_port_name", "StudioOneRackRemote"),
                "channel_count": CHANNEL_COUNT,
                "last_rx_ts": self.last_rx_ts,
                "exclusive_mode": bool(self.config.get("exclusive_mode", True)),
                "invert_send_mute": bool(self.config.get("invert_send_mute", False)),
                "hidden_channels": list(self.config.get("hidden_channels", [])),
                "force_show_channels": list(self.config.get("force_show_channels", [])),
                "others_channel": self.config.get("others_channel"),
                "others_send_slot": self.config.get("others_send_slot"),
                "others_hear": others_hear,
                "others_target": {
                    "channel": acc_ch,
                    "channel_name": target_ch["name"] or f"轨道 {acc_ch + 1}",
                    "send_slot": send_slot,
                    "send_name": send_name,
                    "send_level": send_level,
                    "manual": is_manual_others,
                },
                "vocal_indices": vocal_indices,
                "channels": active_channels,
                "all_channels": enriched_all,
            }

    # --- Incoming MIDI from Studio One / Fender Studio Pro ---
    def on_midi_bytes(self, data: bytes):
        if not data:
            return
        changed = False
        with self.lock:
            self.connected = True
            self.last_rx_ts = time.time()

            if data[0] == 0xF0:
                if len(data) >= 7 and data[:4] == SYSEX_HEADER and data[-1] == 0xF7:
                    kind = data[4]
                    ch = data[5]
                    if 0 <= ch < CHANNEL_COUNT:
                        nibbles = data[6:-1]
                        chars = []
                        for i in range(0, len(nibbles) - 3, 4):
                            code = (
                                ((nibbles[i] & 0x0F) << 12)
                                | ((nibbles[i + 1] & 0x0F) << 8)
                                | ((nibbles[i + 2] & 0x0F) << 4)
                                | (nibbles[i + 3] & 0x0F)
                            )
                            if code != 0:
                                chars.append(chr(code))
                        text = "".join(chars).strip()
                        if not self.synced_from_s1 and kind == 1:
                            for c in self.channels:
                                if not c["has_live_name"]:
                                    c["name"] = ""
                                    c["send0_name"] = ""
                                    c["send1_name"] = ""
                            self.synced_from_s1 = True
                        if kind == 1:
                            self.channels[ch]["name"] = text
                            self.channels[ch]["has_live_name"] = True
                            changed = True
                        elif kind == 2:
                            self.channels[ch]["send0_name"] = text
                            changed = True
                        elif kind == 3:
                            self.channels[ch]["send1_name"] = text
                            changed = True
            elif len(data) >= 3 and (data[0] & 0xF0) == 0xB0:
                midi_ch = data[0] & 0x0F
                cc = data[1] & 0x7F
                val = data[2] & 0x7F
                if midi_ch == 15 and cc == 0x7E:
                    changed = True
                elif 0 <= cc < CHANNEL_COUNT:
                    if midi_ch == 0:
                        self.channels[cc]["monitor"] = val >= 64
                        changed = True
                    elif midi_ch == 1:
                        self.channels[cc]["mute"] = val >= 64
                        changed = True
                    elif midi_ch == 2:
                        self.channels[cc]["volume"] = val
                        changed = True
                    elif midi_ch == 3:
                        self.channels[cc]["send0_mute"] = val >= 64
                        changed = True
                    elif midi_ch == 4:
                        self.channels[cc]["send1_mute"] = val >= 64
                        changed = True
                    elif midi_ch == 5:
                        self.channels[cc]["send0_level"] = val
                        changed = True
                    elif midi_ch == 6:
                        self.channels[cc]["send1_level"] = val
                        changed = True

        if changed:
            self.broadcast()

    # --- Outgoing Controls ---
    def set_others_hear(self, enabled=None, toggle=False):
        with self.lock:
            acc_ch, slot, _ = self._find_others_target()
            current = self._is_others_hear_enabled(acc_ch, slot)
            target_enabled = (not current) if toggle or enabled is None else bool(enabled)

            send_mute = not target_enabled
            if self.config.get("invert_send_mute", False):
                send_mute = not send_mute

            midi_ch = 3 if slot == 0 else 4
            midi_val = 127 if send_mute else 0

            if slot == 0:
                self.channels[acc_ch]["send0_mute"] = send_mute
            else:
                self.channels[acc_ch]["send1_mute"] = send_mute

        if self.midi:
            self.midi.send_cc(midi_ch, acc_ch, midi_val)
        self.broadcast()

    def switch_vocal_track(self, target_idx: int):
        if not (0 <= target_idx < CHANNEL_COUNT):
            return
        commands = []
        with self.lock:
            exclusive = bool(self.config.get("exclusive_mode", True))
            vocals = self._get_vocal_indices()
            if exclusive and target_idx in vocals:
                for idx in vocals:
                    if idx != target_idx:
                        self.channels[idx]["monitor"] = False
                        commands.append((0, idx, 0))
                self.channels[target_idx]["monitor"] = True
                commands.append((0, target_idx, 127))
            else:
                new_val = not self.channels[target_idx]["monitor"]
                self.channels[target_idx]["monitor"] = new_val
                commands.append((0, target_idx, 127 if new_val else 0))

        if self.midi:
            for ch, cc, val in commands:
                self.midi.send_cc(ch, cc, val)
                if len(commands) > 1:
                    time.sleep(0.005)
        self.broadcast()

    def set_monitor(self, ch_idx: int, enabled=None, toggle=False):
        if not (0 <= ch_idx < CHANNEL_COUNT):
            return
        with self.lock:
            cur = self.channels[ch_idx]["monitor"]
            new_val = (not cur) if toggle or enabled is None else bool(enabled)
            self.channels[ch_idx]["monitor"] = new_val
        if self.midi:
            self.midi.send_cc(0, ch_idx, 127 if new_val else 0)
        self.broadcast()

    def mute_all_vocals(self):
        commands = []
        with self.lock:
            for idx in self._get_vocal_indices():
                self.channels[idx]["monitor"] = False
                commands.append((0, idx, 0))
        if self.midi:
            for ch, cc, val in commands:
                self.midi.send_cc(ch, cc, val)
                time.sleep(0.004)
        self.broadcast()

    def set_mute(self, ch_idx: int, enabled=None, toggle=False):
        if not (0 <= ch_idx < CHANNEL_COUNT):
            return
        with self.lock:
            cur = self.channels[ch_idx]["mute"]
            new_val = (not cur) if toggle or enabled is None else bool(enabled)
            self.channels[ch_idx]["mute"] = new_val
        if self.midi:
            self.midi.send_cc(1, ch_idx, 127 if new_val else 0)
        self.broadcast()

    def set_volume(self, ch_idx: int, value: int):
        if not (0 <= ch_idx < CHANNEL_COUNT):
            return
        v = max(0, min(127, int(value)))
        with self.lock:
            self.channels[ch_idx]["volume"] = v
        if self.midi:
            self.midi.send_cc(2, ch_idx, v)
        self.broadcast()

    def set_send_level(self, ch_idx: int, value: int, slot: int = 0):
        if not (0 <= ch_idx < CHANNEL_COUNT):
            return
        v = max(0, min(127, int(value)))
        s = 1 if slot == 1 else 0
        with self.lock:
            if s == 0:
                self.channels[ch_idx]["send0_level"] = v
            else:
                self.channels[ch_idx]["send1_level"] = v
        if self.midi:
            self.midi.send_cc(5 if s == 0 else 6, ch_idx, v)
        self.broadcast()

    def set_track_visibility(self, ch_idx: int, visible: bool):
        """Explicitly show or hide a channel in the vocal panel & game overlay."""
        if not (0 <= ch_idx < CHANNEL_COUNT):
            return
        with self.lock:
            hidden = set(self.config.get("hidden_channels", []))
            force_show = set(self.config.get("force_show_channels", []))
            acc_ch, _, _ = self._find_others_target()
            role = self._classify_channel(self.channels[ch_idx], acc_ch)

            if visible:
                hidden.discard(ch_idx)
                if role != "vocal":
                    force_show.add(ch_idx)
            else:
                force_show.discard(ch_idx)
                hidden.add(ch_idx)

            self.config["hidden_channels"] = sorted(hidden)
            self.config["force_show_channels"] = sorted(force_show)
            save_config(self.config)
        self.broadcast()

    def update_settings(
        self,
        exclusive_mode=None,
        invert_send_mute=None,
        hidden_channels=None,
        force_show_channels=None,
        others_channel="__UNSET__",
        others_send_slot="__UNSET__",
    ):
        with self.lock:
            if exclusive_mode is not None:
                self.config["exclusive_mode"] = bool(exclusive_mode)
            if invert_send_mute is not None:
                self.config["invert_send_mute"] = bool(invert_send_mute)
            if hidden_channels is not None and isinstance(hidden_channels, list):
                self.config["hidden_channels"] = sorted(
                    {int(x) for x in hidden_channels if 0 <= int(x) < CHANNEL_COUNT}
                )
            if force_show_channels is not None and isinstance(force_show_channels, list):
                self.config["force_show_channels"] = sorted(
                    {int(x) for x in force_show_channels if 0 <= int(x) < CHANNEL_COUNT}
                )
            if others_channel != "__UNSET__":
                if others_channel is None or others_channel == "":
                    self.config["others_channel"] = None
                else:
                    idx = int(others_channel)
                    if 0 <= idx < CHANNEL_COUNT:
                        self.config["others_channel"] = idx
            if others_send_slot != "__UNSET__":
                if others_send_slot is None or others_send_slot == "":
                    self.config["others_send_slot"] = None
                else:
                    self.config["others_send_slot"] = 1 if int(others_send_slot) == 1 else 0
            save_config(self.config)
        self.broadcast()

    def request_sync(self):
        if self.midi:
            self.midi.send_cc(15, 0x7F, 0x7F)


class VirtualMidiBridge:
    CALLBACK_TYPE = ctypes.WINFUNCTYPE(
        None, ctypes.c_void_p, ctypes.POINTER(ctypes.c_ubyte), wintypes.DWORD, ctypes.c_void_p
    )

    def __init__(self, port_name: str, on_rx):
        self.port_name = port_name
        self.on_rx = on_rx
        self.dll = None
        self.handle = None
        self._cb_ref = None
        self.send_lock = threading.Lock()

    @property
    def is_open(self):
        return self.handle is not None

    def open(self):
        dll_path = r"C:\Windows\System32\teVirtualMIDI64.dll"
        if not os.path.exists(dll_path):
            raise RuntimeError(
                f"未找到 {dll_path}，请先运行 setup.py（或 一键环境检测与安装.bat）安装 loopMIDI 驱动。"
            )
        self.dll = ctypes.WinDLL(dll_path, use_last_error=True)
        self.dll.virtualMIDICreatePortEx2.argtypes = [
            wintypes.LPCWSTR,
            self.CALLBACK_TYPE,
            ctypes.c_void_p,
            wintypes.DWORD,
            wintypes.DWORD,
        ]
        self.dll.virtualMIDICreatePortEx2.restype = ctypes.c_void_p
        self.dll.virtualMIDISendData.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_ubyte),
            wintypes.DWORD,
        ]
        self.dll.virtualMIDISendData.restype = wintypes.BOOL
        self.dll.virtualMIDIClosePort.argtypes = [ctypes.c_void_p]

        def _callback(port, data_ptr, length, ctx):
            try:
                if length > 0 and data_ptr:
                    raw = bytes(data_ptr[:length])
                    self.on_rx(raw)
            except Exception as exc:
                print(f"[MIDI RX ERR] {exc}")

        self._cb_ref = self.CALLBACK_TYPE(_callback)
        ctypes.set_last_error(0)
        self.handle = self.dll.virtualMIDICreatePortEx2(
            self.port_name, self._cb_ref, None, 65535, TE_VM_FLAGS_PARSE_RX
        )
        if not self.handle:
            err = ctypes.get_last_error()
            raise RuntimeError(
                f"创建虚拟 MIDI 端口 '{self.port_name}' 失败 (err={err}: {ctypes.FormatError(err)})。\n"
                f"请运行 setup.py 重新安装或激活 loopMIDI 驱动。"
            )
        print(f"[MIDI] 虚拟 MIDI 端口已就绪: {self.port_name}")

    def send_raw(self, payload: bytes):
        if not self.handle or not payload:
            return False
        buf = (ctypes.c_ubyte * len(payload))(*payload)
        with self.send_lock:
            return bool(self.dll.virtualMIDISendData(self.handle, buf, len(payload)))

    def send_cc(self, channel: int, cc: int, value: int):
        msg = bytes([0xB0 | (channel & 0x0F), cc & 0x7F, value & 0x7F])
        return self.send_raw(msg)

    def close(self):
        if self.handle and self.dll:
            try:
                self.dll.virtualMIDIClosePort(self.handle)
            except Exception:
                pass
            self.handle = None
            print(f"[MIDI] 已关闭虚拟 MIDI 端口: {self.port_name}")


# =============================================================================
# HTTP + SSE Server
# =============================================================================
STATE = StudioOneState()


class RemoteHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):
        pass

    def _send_json(self, obj, status=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self):
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return {}

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == "/" or path == "/index.html":
            index_path = os.path.join(WEB_DIR, "index.html")
            try:
                with open(index_path, "rb") as f:
                    body = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
            except FileNotFoundError:
                self.send_error(404, "index.html not found")
            return

        if path == "/api/state":
            self._send_json(STATE.get_snapshot())
            return

        if path == "/api/events":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()

            q = STATE.add_listener()
            try:
                init_payload = f"data: {json.dumps(STATE.get_snapshot(), ensure_ascii=False)}\n\n".encode("utf-8")
                self.wfile.write(init_payload)
                self.wfile.flush()
                while True:
                    try:
                        chunk = q.get(timeout=15)
                        self.wfile.write(chunk)
                        self.wfile.flush()
                    except queue.Empty:
                        self.wfile.write(b": ping\n\n")
                        self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                pass
            finally:
                STATE.remove_listener(q)
            return

        self.send_error(404, "Not Found")

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        body = self._read_json()

        if path == "/api/others_hear":
            STATE.set_others_hear(
                enabled=body.get("enabled"),
                toggle=bool(body.get("toggle", False)),
            )
            self._send_json({"ok": True, "state": STATE.get_snapshot()})
            return

        if path == "/api/switch_track":
            STATE.switch_vocal_track(int(body.get("channel", -1)))
            self._send_json({"ok": True, "state": STATE.get_snapshot()})
            return

        if path == "/api/monitor":
            STATE.set_monitor(
                int(body.get("channel", -1)),
                enabled=body.get("enabled"),
                toggle=bool(body.get("toggle", False)),
            )
            self._send_json({"ok": True, "state": STATE.get_snapshot()})
            return

        if path == "/api/mute_all_vocals":
            STATE.mute_all_vocals()
            self._send_json({"ok": True, "state": STATE.get_snapshot()})
            return

        if path == "/api/mute":
            STATE.set_mute(
                int(body.get("channel", -1)),
                enabled=body.get("enabled"),
                toggle=bool(body.get("toggle", False)),
            )
            self._send_json({"ok": True, "state": STATE.get_snapshot()})
            return

        if path == "/api/volume":
            STATE.set_volume(int(body.get("channel", -1)), int(body.get("value", 96)))
            self._send_json({"ok": True})
            return

        if path == "/api/send_level":
            STATE.set_send_level(
                int(body.get("channel", 0)),
                int(body.get("value", 96)),
                slot=int(body.get("slot", 0)),
            )
            self._send_json({"ok": True})
            return

        if path == "/api/track_visibility":
            STATE.set_track_visibility(
                int(body.get("channel", -1)),
                bool(body.get("visible", True)),
            )
            self._send_json({"ok": True, "state": STATE.get_snapshot()})
            return

        if path == "/api/smart_detect":
            STATE.smart_detect_reset()
            self._send_json({"ok": True, "state": STATE.get_snapshot()})
            return

        if path == "/api/settings":
            STATE.update_settings(
                exclusive_mode=body.get("exclusive_mode"),
                invert_send_mute=body.get("invert_send_mute"),
                hidden_channels=body.get("hidden_channels"),
                force_show_channels=body.get("force_show_channels"),
                others_channel=body["others_channel"] if "others_channel" in body else "__UNSET__",
                others_send_slot=body["others_send_slot"] if "others_send_slot" in body else "__UNSET__",
            )
            self._send_json({"ok": True, "state": STATE.get_snapshot()})
            return

        if path == "/api/sync":
            STATE.request_sync()
            self._send_json({"ok": True})
            return

        self.send_error(404, "Unknown API endpoint")


def start_sync_poller(stop_event: threading.Event):
    while not stop_event.is_set():
        if not STATE.connected:
            STATE.request_sync()
        stop_event.wait(3.0)


def main():
    port = int(os.environ.get("S1_REMOTE_PORT", STATE.config.get("port", 8765)))
    midi_port_name = str(STATE.config.get("midi_port_name", "StudioOneRackRemote"))

    # Prevent duplicate server binding on the same port
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        probe.bind(("0.0.0.0", port))
    except OSError:
        print(f"[INFO] 端口 {port} 已被占用，控制台服务可能已在后台运行。")
        return
    finally:
        probe.close()

    midi = VirtualMidiBridge(midi_port_name, STATE.on_midi_bytes)
    try:
        midi.open()
        STATE.attach_midi(midi)
    except Exception as exc:
        print(f"[WARN] {exc}")
        print("[WARN] 服务将以预览模式启动（无法与 DAW 通信，请先运行 setup.py 安装驱动）。")

    stop_event = threading.Event()
    threading.Thread(target=start_sync_poller, args=(stop_event,), daemon=True).start()

    server = ThreadingHTTPServer(("0.0.0.0", port), RemoteHandler)
    lan_ips = get_lan_ips()
    print("=" * 60)
    print("  Studio One / Fender Studio Pro 无线机架控制台已启动")
    print("=" * 60)
    print(f"  虚拟 MIDI 端口 : {midi_port_name} (32 轨道)")
    print(f"  本机访问地址   : http://127.0.0.1:{port}")
    for ip in lan_ips:
        print(f"  iPad / 手机访问: http://{ip}:{port}")
    print("=" * 60)
    print("  按 Ctrl+C 退出服务。")

    STATE.request_sync()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[INFO] 正在关闭服务...")
    finally:
        stop_event.set()
        server.server_close()
        midi.close()


if __name__ == "__main__":
    main()
