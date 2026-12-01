r"""
Studio One / Fender Studio Pro 无线机架控制台 — 一键环境检测与安装向导
功能：
  1. 检测 Python 版本与 Pillow（游戏悬浮顶栏依赖），支持一键 pip 安装
  2. 检测 loopMIDI / teVirtualMIDI64.dll 虚拟 MIDI 驱动（含真实端口创建探针），支持 winget 一键安装
  3. 自动扫描全盘、注册表与运行中进程，识别 Studio One 6 / 7 / 8 与 Fender Studio Pro 安装目录
     并将 32 轨控制面写入 <DAW>\Devices\Custom\StudioOneRackRemote（必要时自动提权）
  4. 检测并可选放行 Windows 防火墙端口（供 iPad / 手机局域网访问）

用法：
  python setup.py          交互式完整检测与安装
  python setup.py --check  仅执行环境诊断报告，不修改系统
"""

import ctypes
from ctypes import wintypes
import json
import os
import shutil
import string
import subprocess
import sys
import winreg

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEVICE_SRC_DIR = os.path.join(BASE_DIR, "device", "StudioOneRackRemote")
DEVICE_FOLDER_NAME = "StudioOneRackRemote"
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
EXAMPLE_CONFIG_PATH = os.path.join(BASE_DIR, "config.example.json")

DAW_NAME_KEYWORDS = (
    "studio one",
    "fender studio",
    "studio pro",
)

COMMON_RELATIVE_PATHS = [
    r"Program Files\PreSonus\Studio One 6",
    r"Program Files\PreSonus\Studio One 7",
    r"Program Files\PreSonus\Studio One 8",
    r"Program Files\Fender\Studio Pro",
    r"Program Files\Fender\Studio Pro 8",
    r"Program Files\Fender\Studio Pro 9",
    r"Program Files\Fender\Fender Studio Pro",
    r"Studio One 6",
    r"Studio One 7",
    r"Studio One 8",
    r"Fender Studio Pro",
    r"Studio Pro 8",
]


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def get_configured_port() -> int:
    for p in (CONFIG_PATH, EXAMPLE_CONFIG_PATH):
        if os.path.exists(p):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    return int(json.load(f).get("port", 8765))
            except Exception:
                pass
    return 8765


# =============================================================================
# 1. Python & Pillow Check
# =============================================================================
def check_pillow():
    try:
        import PIL  # noqa: F401
        return True, getattr(PIL, "__version__", "installed")
    except Exception:
        return False, None


# =============================================================================
# 2. loopMIDI / teVirtualMIDI64.dll Live Probe
# =============================================================================
def check_virtual_midi():
    dll_path = r"C:\Windows\System32\teVirtualMIDI64.dll"
    if not os.path.exists(dll_path):
        return False, "未找到 teVirtualMIDI64.dll（尚未安装 loopMIDI）"

    cb_type = ctypes.WINFUNCTYPE(
        None, ctypes.c_void_p, ctypes.POINTER(ctypes.c_ubyte), wintypes.DWORD, ctypes.c_void_p
    )
    try:
        dll = ctypes.WinDLL(dll_path, use_last_error=True)
        dll.virtualMIDICreatePortEx2.argtypes = [
            wintypes.LPCWSTR, cb_type, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD
        ]
        dll.virtualMIDICreatePortEx2.restype = ctypes.c_void_p
        dll.virtualMIDIClosePort.argtypes = [ctypes.c_void_p]

        cb = cb_type(lambda *args: None)
        ctypes.set_last_error(0)
        handle = dll.virtualMIDICreatePortEx2("StudioOneRackRemote_Probe", cb, None, 65535, 1)
        if not handle:
            err = ctypes.get_last_error()
            return False, f"DLL 存在但驱动服务未激活 (err={err}: {ctypes.FormatError(err).strip()})"
        dll.virtualMIDIClosePort(handle)
        return True, "虚拟 MIDI 驱动正常（实测创建/关闭端口通过）"
    except Exception as e:
        return False, f"驱动检测异常: {e}"


def has_winget() -> bool:
    return shutil.which("winget") is not None


# =============================================================================
# 3. Studio One 6/7/8 & Fender Studio Pro Auto-Discovery
# =============================================================================
def _normalize_daw_dir(path: str):
    if not path:
        return None
    p = path.strip().strip('"').rstrip("\\/")
    if not p:
        return None
    if os.path.isfile(p):
        p = os.path.dirname(p)
    if os.path.isdir(os.path.join(p, "Devices")):
        return os.path.normpath(p)
    return None


def _scan_registry_daws() -> list:
    found = []
    roots = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    ]
    for hive, subkey in roots:
        try:
            with winreg.OpenKey(hive, subkey) as key:
                count = winreg.QueryInfoKey(key)[0]
                for i in range(count):
                    try:
                        name = winreg.EnumKey(key, i)
                        with winreg.OpenKey(key, name) as app_key:
                            disp = ""
                            try:
                                disp = str(winreg.QueryValueEx(app_key, "DisplayName")[0])
                            except OSError:
                                pass
                            if not any(k in disp.lower() for k in DAW_NAME_KEYWORDS):
                                continue
                            for val_name in ("InstallLocation", "DisplayIcon"):
                                try:
                                    raw = str(winreg.QueryValueEx(app_key, val_name)[0])
                                    raw = raw.split(",")[0]
                                    norm = _normalize_daw_dir(raw)
                                    if norm:
                                        found.append((disp or os.path.basename(norm), norm))
                                except OSError:
                                    pass
                    except OSError:
                        continue
        except OSError:
            continue
    return found


def _scan_drives_daws() -> list:
    found = []
    for letter in string.ascii_uppercase:
        drive = f"{letter}:\\"
        if not os.path.isdir(drive):
            continue
        for rel in COMMON_RELATIVE_PATHS:
            cand = os.path.join(drive, rel)
            norm = _normalize_daw_dir(cand)
            if norm:
                found.append((os.path.basename(norm), norm))
    return found


def _scan_running_daws() -> list:
    found = []
    try:
        out = subprocess.check_output(
            [
                "powershell", "-NoProfile", "-Command",
                "Get-Process | Where-Object { $_.Name -match 'Studio One|Studio Pro' } | Select-Object -ExpandProperty Path"
            ],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=5,
        )
        for line in out.splitlines():
            norm = _normalize_daw_dir(line)
            if norm:
                found.append((os.path.basename(norm) + " (运行中)", norm))
    except Exception:
        pass
    return found


def discover_daws() -> list:
    """Return deduplicated list of dicts: {name, dir, device_dir, installed}."""
    seen = {}
    for source in (_scan_running_daws(), _scan_registry_daws(), _scan_drives_daws()):
        for label, d in source:
            key = os.path.normcase(d)
            if key not in seen:
                dev_dir = os.path.join(d, "Devices", "Custom", DEVICE_FOLDER_NAME)
                seen[key] = {
                    "name": label,
                    "dir": d,
                    "device_dir": dev_dir,
                    "installed": os.path.isfile(os.path.join(dev_dir, f"{DEVICE_FOLDER_NAME}.device")),
                }
    return list(seen.values())


def install_device_to_daw(daw_dir: str) -> tuple[bool, str]:
    if not os.path.isdir(DEVICE_SRC_DIR):
        return False, f"缺少源目录: {DEVICE_SRC_DIR}"
    target_dir = os.path.join(daw_dir, "Devices", "Custom", DEVICE_FOLDER_NAME)
    try:
        os.makedirs(target_dir, exist_ok=True)
        for fname in os.listdir(DEVICE_SRC_DIR):
            src = os.path.join(DEVICE_SRC_DIR, fname)
            dst = os.path.join(target_dir, fname)
            if os.path.isfile(src):
                shutil.copy2(src, dst)
        return True, f"已写入控制面到: {target_dir}"
    except PermissionError:
        # Program Files requires UAC elevation — launch elevated PowerShell copy cleanly
        print(f"  [权限] {target_dir} 需要管理员权限，正在请求 UAC 授权写入...")
        ps_cmd = (
            f"New-Item -ItemType Directory -Force -Path '{target_dir}' | Out-Null; "
            f"Copy-Item -Force -Path '{DEVICE_SRC_DIR}\\*' -Destination '{target_dir}'"
        )
        ret = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", "powershell.exe", f'-NoProfile -Command "{ps_cmd}"', None, 0
        )
        if ret > 32:
            # Wait briefly for elevated copy to finish
            import time
            for _ in range(25):
                if os.path.isfile(os.path.join(target_dir, f"{DEVICE_FOLDER_NAME}.device")):
                    return True, f"已通过管理员权限写入: {target_dir}"
                time.sleep(0.2)
            return False, "UAC 窗口未确认或复制超时，请以管理员身份重试。"
        return False, "用户取消了管理员权限授权。"
    except Exception as e:
        return False, f"写入失败: {e}"


# =============================================================================
# 4. Windows Firewall Check
# =============================================================================
def check_firewall_rule(port: int) -> bool:
    try:
        out = subprocess.check_output(
            ["netsh", "advfirewall", "firewall", "show", "rule", "name=all"],
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="gbk",
            errors="ignore",
            timeout=6,
        )
        return (f"StudioOneRackRemote_{port}" in out) or (f"StudioOne_iPadRemote_{port}" in out)
    except Exception:
        return False


def add_firewall_rule(port: int) -> bool:
    rule_name = f"StudioOneRackRemote_{port}"
    args = (
        f'advfirewall firewall add rule name="{rule_name}" '
        f'dir=in action=allow protocol=TCP localport={port}'
    )
    ret = ctypes.windll.shell32.ShellExecuteW(None, "runas", "netsh.exe", args, None, 0)
    return ret > 32


# =============================================================================
# Interactive CLI Wizard
# =============================================================================
def ask_yn(prompt: str, default_yes: bool = True) -> bool:
    hint = "[Y/n]" if default_yes else "[y/N]"
    ans = input(f"{prompt} {hint}: ").strip().lower()
    if not ans:
        return default_yes
    return ans in ("y", "yes", "1", "是")


def main():
    check_only = "--check" in sys.argv
    port = get_configured_port()

    print("=" * 66)
    print("  Studio One 6/7/8 & Fender Studio Pro 无线机架控制台 — 环境向导")
    print("=" * 66)

    # 1. Python & Pillow
    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    has_pil, pil_ver = check_pillow()
    print(f"\n[1/4] Python 环境")
    print(f"  - Python 版本 : {py_ver} (OK)")
    if has_pil:
        print(f"  - Pillow 图像库: 已安装 v{pil_ver}（游戏悬浮顶栏可用）")
    else:
        print("  - Pillow 图像库: 未安装（网页/iPad 控制台不受影响，但游戏悬浮顶栏需要 Pillow）")
        if not check_only and ask_yn("  是否立即自动安装 Pillow (pip install Pillow)?", True):
            subprocess.call([sys.executable, "-m", "pip", "install", "Pillow"])

    # 2. loopMIDI / Virtual MIDI Driver
    midi_ok, midi_msg = check_virtual_midi()
    print(f"\n[2/4] 虚拟 MIDI 驱动 (loopMIDI / teVirtualMIDI64.dll)")
    print(f"  - 状态: {'[OK] ' if midi_ok else '[缺失] '}{midi_msg}")
    if not midi_ok and not check_only:
        if has_winget():
            if ask_yn("  检测到系统自带 winget，是否一键安装 TobiasErichsen.loopMIDI?", True):
                print("  正在安装 loopMIDI，请按提示确认...")
                subprocess.call([
                    "winget", "install", "--id", "TobiasErichsen.loopMIDI", "-e",
                    "--accept-source-agreements", "--accept-package-agreements",
                ])
                midi_ok, midi_msg = check_virtual_midi()
                print(f"  - 安装后复测: {'[OK] ' if midi_ok else '[未就绪] '}{midi_msg}")
        else:
            print("  请手动下载安装 loopMIDI: https://www.tobias-erichsen.de/software/loopmidi.html")

    # 3. DAW Auto-Discovery & Control Surface Installation
    daws = discover_daws()
    print(f"\n[3/4] 扫描 Studio One 6/7/8 与 Fender Studio Pro 安装目录")
    if daws:
        for idx, d in enumerate(daws, 1):
            mark = "已安装控制面" if d["installed"] else "未安装控制面"
            print(f"  [{idx}] {d['name']}  ({mark})")
            print(f"      路径: {d['dir']}")
    else:
        print("  - 未在默认路径/注册表中发现 Studio One 或 Fender Studio Pro。")

    if not check_only:
        if daws:
            if ask_yn("\n  是否将 32 轨控制面 (StudioOneRackRemote) 写入以上所有检测到的 DAW?", True):
                for d in daws:
                    ok, msg = install_device_to_daw(d["dir"])
                    print(f"  -> {'[OK]' if ok else '[失败]'} {msg}")
        if ask_yn("  需要手动输入其他 Studio One / Fender Studio Pro 安装目录吗?", not bool(daws)):
            while True:
                custom = input("  请粘贴 DAW 安装目录（包含 Devices 文件夹，直接回车跳过）: ").strip()
                if not custom:
                    break
                norm = _normalize_daw_dir(custom)
                if not norm:
                    print("  [错误] 该目录下未找到 Devices 文件夹，请确认路径（例如 C:\\Program Files\\Fender\\Studio Pro 8）。")
                    continue
                ok, msg = install_device_to_daw(norm)
                print(f"  -> {'[OK]' if ok else '[失败]'} {msg}")
                break

    # 4. Firewall
    fw_ok = check_firewall_rule(port)
    print(f"\n[4/4] Windows 防火墙局域网访问检测 (TCP 端口 {port})")
    print(f"  - 状态: {'[OK] 已检测到放行规则' if fw_ok else '[提示] 未检测到专用放行规则（仅本机游戏顶栏可忽略，iPad/手机访问建议放行）'}")
    if not fw_ok and not check_only:
        if ask_yn(f"  是否添加 Windows 防火墙入站放行规则 (TCP {port})?", True):
            if add_firewall_rule(port):
                print("  -> [OK] 已请求管理员添加防火墙规则。")
            else:
                print("  -> [跳过] 未添加防火墙规则。")

    # Ensure config.json exists
    if not check_only and not os.path.exists(CONFIG_PATH) and os.path.exists(EXAMPLE_CONFIG_PATH):
        shutil.copy2(EXAMPLE_CONFIG_PATH, CONFIG_PATH)

    print("\n" + "=" * 66)
    print("  下一步（仅首次需要在 DAW 里设置一次）：")
    print("  1. 运行 scripts\\启动控制台服务.bat（或 后台静默启动服务.vbs）")
    print("  2. 重启 Studio One 6/7/8 或 Fender Studio Pro")
    print("  3. 打开 选项 -> 外部设备 -> 添加 -> Custom -> StudioOneRackRemote")
    print("     将「接收自」和「发送至」都选为 StudioOneRackRemote，点确定即可！")
    print("  4. 局域网 iPad/手机打开终端显示的地址；打游戏可双击 scripts\\启动游戏悬浮顶栏.vbs")
    print("=" * 66)


if __name__ == "__main__":
    main()
