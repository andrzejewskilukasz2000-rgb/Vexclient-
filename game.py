import shlex
import subprocess
from pathlib import Path

import requests
from minecraft_launcher_lib import command, install, utils

from . import __version__
from .config import DATA_DIR, write_json

FABRIC_META = "https://meta.fabricmc.net/v2/versions"
LOG_FILE = DATA_DIR / "logs" / "game.log"

G1GC = [
    "-XX:+UseG1GC",
    "-XX:+ParallelRefProcEnabled",
    "-XX:MaxGCPauseMillis=50",
    "-XX:+UnlockExperimentalVMOptions",
    "-XX:G1NewSizePercent=20",
    "-XX:G1ReservePercent=20",
    "-XX:G1HeapRegionSize=16M",
]
AIKAR = [
    "-XX:+UseG1GC",
    "-XX:+ParallelRefProcEnabled",
    "-XX:MaxGCPauseMillis=200",
    "-XX:+UnlockExperimentalVMOptions",
    "-XX:+DisableExplicitGC",
    "-XX:+AlwaysPreTouch",
    "-XX:G1NewSizePercent=30",
    "-XX:G1MaxNewSizePercent=40",
    "-XX:G1HeapRegionSize=8M",
    "-XX:G1ReservePercent=20",
    "-XX:G1HeapWastePercent=5",
    "-XX:G1MixedGCCountTarget=4",
    "-XX:InitiatingHeapOccupancyPercent=15",
    "-XX:G1MixedGCLiveThresholdPercent=90",
    "-XX:G1RSetUpdatingPauseTimePercent=5",
    "-XX:SurvivorRatio=32",
    "-XX:+PerfDisableSharedMem",
    "-XX:MaxTenuringThreshold=1",
]
JVM_PRESETS = {"G1GC": G1GC, "Aikar": AIKAR, "Brak": []}

PROFILES = {
    "Max FPS": {
        "jvm": "Aikar",
        "ram": 6,
        "options": {
            "renderDistance": "8",
            "simulationDistance": "5",
            "maxFps": "260",
            "enableVsync": "false",
            "graphicsMode": "0",
            "cutoutLeaves": "false",
            "improvedTransparency": "false",
            "ao": "false",
            "particles": "2",
            "entityShadows": "false",
            "entityDistanceScaling": "0.75",
            "biomeBlendRadius": "0",
            "renderClouds": '"false"',
        },
    },
    "Balans": {
        "jvm": "G1GC",
        "ram": 4,
        "options": {
            "renderDistance": "12",
            "simulationDistance": "8",
            "maxFps": "260",
            "enableVsync": "false",
            "graphicsMode": "1",
            "cutoutLeaves": "true",
            "improvedTransparency": "false",
            "ao": "true",
            "particles": "1",
            "entityShadows": "true",
            "entityDistanceScaling": "1.0",
            "biomeBlendRadius": "2",
            "renderClouds": '"fast"',
        },
    },
}


class GameError(Exception):
    pass


def _get(url: str):
    response = requests.get(url, timeout=20)
    response.raise_for_status()
    return response.json()


def list_versions(loader: str) -> list[str]:
    if loader == "fabric":
        return [v["version"] for v in _get(f"{FABRIC_META}/game") if v["stable"]]
    return [v["id"] for v in utils.get_version_list() if v["type"] == "release"]


def installed_fabric(root: Path, version: str) -> str | None:
    files = [
        p
        for p in (root / "versions").glob(f"fabric-loader-*-{version}")
        if (p / f"{p.name}.json").is_file()
    ]
    return max(files, key=lambda p: p.stat().st_mtime).name if files else None


def ensure_fabric(root: Path, version: str) -> str:
    """Zapisuje profil najnowszego stabilnego Fabrica i zwraca identyfikator wersji."""
    try:
        loaders = _get(f"{FABRIC_META}/loader/{version}")
        if not loaders:
            raise GameError(f"Fabric nie obsługuje wersji {version}.")
        loader = next((x for x in loaders if x["loader"]["stable"]), loaders[0])
        number = loader["loader"]["version"]
        version_id = f"fabric-loader-{number}-{version}"
        target = root / "versions" / version_id / f"{version_id}.json"
        if not target.is_file():
            profile = _get(f"{FABRIC_META}/loader/{version}/{number}/profile/json")
            profile["id"] = version_id
            write_json(target, profile)
        return version_id
    except requests.RequestException as error:
        local = installed_fabric(root, version)
        if local:
            return local
        raise GameError(f"Nie można pobrać Fabrica: {error}") from error


def apply_options(instance: Path, values: dict[str, str]) -> None:
    path = instance / "options.txt"
    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    remaining = dict(values)
    result = []
    for line in lines:
        key = line.split(":", 1)[0]
        result.append(f"{key}:{remaining.pop(key)}" if key in remaining else line)
    result.extend(f"{key}:{value}" for key, value in remaining.items())
    instance.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(result) + "\n", encoding="utf-8")


def jvm_arguments(config: dict) -> list[str]:
    ram = config["ram_gb"]
    preset = config["jvm_preset"]
    start = ram if preset == "Aikar" else min(2, ram)
    extra = shlex.split(config["extra_jvm"].replace("\\", "\\\\"))
    return [
        f"-Xms{start}G",
        f"-Xmx{ram}G",
        "-XX:+IgnoreUnrecognizedVMOptions",
        *JVM_PRESETS.get(preset, G1GC),
        *extra,
    ]


def launch(config: dict, instance: Path, session: dict, callbacks: dict) -> subprocess.Popen:
    root = Path(config["game_dir"])
    root.mkdir(parents=True, exist_ok=True)
    instance.mkdir(parents=True, exist_ok=True)
    version = config["version"]
    if config["loader"] == "fabric":
        callbacks["setStatus"]("Sprawdzanie Fabrica…")
        version_id = ensure_fabric(root, version)
    else:
        version_id = version

    callbacks["setStatus"](f"Instalowanie i sprawdzanie plików {version}…")
    install.install_minecraft_version(version_id, str(root), callback=callbacks)

    if config["graphics_pending"] in PROFILES:
        apply_options(instance, PROFILES[config["graphics_pending"]]["options"])

    options = {
        **session,
        "jvmArguments": jvm_arguments(config),
        "launcherName": "VexClient",
        "launcherVersion": __version__,
        "gameDirectory": str(instance),
        "customResolution": True,
        "resolutionWidth": str(config["width"]),
        "resolutionHeight": str(config["height"]),
    }
    if config["java_path"]:
        if not Path(config["java_path"]).is_file():
            raise GameError("Ścieżka do Javy w Ustawieniach jest nieprawidłowa.")
        options["executablePath"] = config["java_path"]

    callbacks["setStatus"]("Uruchamianie gry…")
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    with LOG_FILE.open("wb") as log:
        return subprocess.Popen(
            command.get_minecraft_command(version_id, str(root), options),
            cwd=instance,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
