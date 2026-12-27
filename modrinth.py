import hashlib
import json
import os
from pathlib import Path
from typing import Callable

import requests

from . import __version__
from .config import read_json, write_json

API = "https://api.modrinth.com/v2"
HEADERS = {"User-Agent": f"VexClient/{__version__} (desktop Minecraft launcher)"}
INDEX_NAME = "vex-mods.json"
DISABLED = ".jar.disabled"
FPS_PACK = {
    "fabric-api": "Fabric API",
    "sodium": "Sodium",
    "lithium": "Lithium",
    "ferrite-core": "FerriteCore",
    "entityculling": "Entity Culling",
    "immediatelyfast": "ImmediatelyFast",
}


class ModError(Exception):
    pass


def _get(path: str, **params):
    response = requests.get(f"{API}{path}", params=params, headers=HEADERS, timeout=20)
    response.raise_for_status()
    return response.json()


def search(query: str, version: str, offset: int = 0) -> tuple[list[dict], int]:
    facets = [["project_type:mod"], ["categories:fabric"], [f"versions:{version}"]]
    data = _get(
        "/search",
        query=query,
        facets=json.dumps(facets),
        index="relevance" if query else "downloads",
        offset=offset,
        limit=20,
    )
    return data["hits"], data["total_hits"]


def _find_version(project: str, version: str) -> dict:
    versions = _get(
        f"/project/{project}/version",
        loaders=json.dumps(["fabric"]),
        game_versions=json.dumps([version]),
    )
    if not versions:
        raise ModError(f"brak wydania dla Fabric {version}")
    return next((v for v in versions if v["version_type"] == "release"), versions[0])


def _download(file: dict, target: Path) -> None:
    temp = target.with_name(target.name + ".part")
    digest = hashlib.sha512()
    try:
        with requests.get(file["url"], headers=HEADERS, stream=True, timeout=30) as response:
            response.raise_for_status()
            with temp.open("wb") as output:
                for chunk in response.iter_content(65536):
                    output.write(chunk)
                    digest.update(chunk)
        if digest.hexdigest() != file["hashes"]["sha512"]:
            raise ModError("niezgodna suma kontrolna pliku")
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)


def _mod_path(folder: Path, filename: str) -> Path:
    if Path(filename).name != filename or "\\" in filename or not filename.endswith(".jar"):
        raise ModError("nieprawidłowa nazwa pliku")
    return folder / filename


def install_mods(
    projects: dict[str, str], version: str, folder: Path, status: Callable[[str], None]
) -> tuple[list[str], list[str]]:
    """Pobiera mody z wymaganymi zależnościami. Zwraca listy: pobrane, błędy."""
    index = read_json(folder / INDEX_NAME)
    pending = list(projects.items())
    seen: set[str] = set()
    done: list[str] = []
    errors: list[str] = []
    while pending:
        project, title = pending.pop(0)
        if project in seen:
            continue
        seen.add(project)
        name = title or project
        try:
            status(f"Pobieranie: {name}")
            release = _find_version(project, version)
            project_id = release["project_id"]
            if project_id in seen and project_id != project:
                continue
            seen.add(project_id)
            if not title:
                name = _get(f"/project/{project_id}")["title"]
            files = release["files"]
            if not files:
                raise ModError("wydanie nie zawiera plików")
            file = next((f for f in files if f["primary"]), files[0])
            target = _mod_path(folder, file["filename"])
            disabled = target.with_name(target.name + ".disabled")
            if not target.is_file() and not disabled.is_file():
                _download(file, target)
            old = index.get(project_id, {}).get("file")
            if old and old != target.name:
                for suffix in ("", ".disabled"):
                    (folder / (old + suffix)).unlink(missing_ok=True)
            index[project_id] = {"title": name, "file": target.name}
            write_json(folder / INDEX_NAME, index)
            done.append(name)
            for dependency in release["dependencies"]:
                if dependency["dependency_type"] != "required":
                    continue
                required = dependency.get("project_id")
                if not required and dependency.get("version_id"):
                    required = _get(f"/version/{dependency['version_id']}")["project_id"]
                if required:
                    pending.append((required, ""))
        except (requests.RequestException, OSError, ModError) as error:
            errors.append(f"{name}: {error}")
    return done, errors


def installed(folder: Path) -> list[dict]:
    titles = {entry["file"]: entry["title"] for entry in read_json(folder / INDEX_NAME).values()}
    mods = []
    for path in folder.iterdir():
        if path.is_file() and path.name.endswith((".jar", DISABLED)):
            base = path.name.removesuffix(".disabled")
            mods.append(
                {"path": path, "title": titles.get(base, base), "enabled": path.suffix == ".jar"}
            )
    return sorted(mods, key=lambda mod: mod["title"].lower())


def set_enabled(path: Path, enabled: bool) -> Path:
    name = path.name.removesuffix(".disabled") + ("" if enabled else ".disabled")
    target = path.with_name(name)
    if target != path:
        if target.exists():
            raise ModError(f"Plik {name} już istnieje.")
        path.rename(target)
    return target


def remove(path: Path) -> None:
    base = path.name.removesuffix(".disabled")
    path.unlink(missing_ok=True)
    index_file = path.parent / INDEX_NAME
    index = read_json(index_file)
    write_json(index_file, {k: v for k, v in index.items() if v["file"] != base})
