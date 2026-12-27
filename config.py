import ctypes
import json
import os
import sys
from pathlib import Path

DATA_DIR = Path(os.environ.get("APPDATA", str(Path.home()))) / "VexClient"
CONFIG_FILE = DATA_DIR / "config.json"

DEFAULTS = {
    "version": "1.21.11",
    "loader": "fabric",
    "ram_gb": 4,
    "jvm_preset": "G1GC",
    "profile": "Balans",
    "graphics_pending": "",
    "extra_jvm": "",
    "java_path": "",
    "game_dir": str(DATA_DIR / "minecraft"),
    "client_id": "",
    "width": 1280,
    "height": 720,
    "minimize_on_play": True,
}


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(temp, path)


def read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


class Config(dict):
    def __init__(self):
        super().__init__(DEFAULTS)
        for key, value in read_json(CONFIG_FILE).items():
            if key in DEFAULTS and type(value) is type(DEFAULTS[key]):
                self[key] = value

    def save(self, **changes) -> None:
        self.update(changes)
        write_json(CONFIG_FILE, dict(self))

    def instance_dir(self, loader: str | None = None) -> Path:
        name = f"{self['version']}-{loader or self['loader']}"
        return Path(self["game_dir"]) / "instances" / name

    def mods_dir(self) -> Path:
        path = self.instance_dir("fabric") / "mods"
        path.mkdir(parents=True, exist_ok=True)
        return path


class _MemoryStatus(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def total_ram_gb() -> int:
    if sys.platform == "win32":
        status = _MemoryStatus()
        status.dwLength = ctypes.sizeof(status)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return max(2, round(status.ullTotalPhys / 1024**3))
    return 8
