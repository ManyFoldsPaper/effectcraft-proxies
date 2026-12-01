"""Core logic: read a project, encode proxies, write them back.

No Qt and no EffectCraft CLI are needed here, so this module is fully
portable and testable.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

# EffectCraft stores time in integer ticks of 1/254016000000 s.
TICKS_PER_SECOND = 254_016_000_000

PROXY_WIDTHS = (480, 640, 960)

Log = Callable[[str], None]
Progress = Callable[[int, str], None]
StopCheck = Callable[[], bool]


class ProxyError(RuntimeError):
    """Something the user can act on."""


@dataclass
class Clip:
    item_id: int
    name: str
    path: str
    width: int
    height: int
    duration: float
    kind: dict

    @property
    def stem(self) -> str:
        return Path(self.name).stem or f"clip-{self.item_id}"


@dataclass
class Result:
    encoded: int = 0
    reused: int = 0
    enabled: int = 0
    missing_sources: list[str] = field(default_factory=list)
    missing_proxies: list[str] = field(default_factory=list)
    proxy_dir: Path | None = None
    backup: Path | None = None

    @property
    def total(self) -> int:
        return self.encoded + self.reused


@dataclass
class RemovalResult:
    clips: int = 0
    files_deleted: int = 0
    bytes_freed: int = 0
    backup: Path | None = None


# ------------------------------------------------------------------ paths

def default_proxy_root() -> Path:
    """Where proxies go by default, per platform."""
    override = os.environ.get("EFFECTCRAFT_PROXY_DIR")
    if override:
        return Path(override).expanduser()
    home = Path.home()
    if sys.platform == "darwin":
        return home / "Movies" / "effectcraft-proxies"
    return home / "Videos" / "effectcraft-proxies"


def slugify(text: str) -> str:
    keep = "-_."
    out = "".join(c.lower() if (c.isalnum() or c in keep) else "-" for c in text)
    while "--" in out:
        out = out.replace("--", "-")
    return out.strip("-.") or "project"


def proxy_dir_for(project_path: Path, root: Path | None = None) -> Path:
    root = Path(root) if root else default_proxy_root()
    return root / slugify(Path(project_path).stem)


def proxy_filename(clip: Clip) -> str:
    return f"{clip.stem}.proxy.mov"


def fit_size(width: int, height: int, target_width: int) -> tuple[int, int]:
    """Scale to target width, keep aspect, force even dimensions."""
    if width <= 0 or height <= 0:
        return target_width, target_width
    scale = target_width / width
    w = max(2, int(round(target_width / 2.0) * 2))
    h = max(2, int(round(height * scale / 2.0) * 2))
    return w, h


# ------------------------------------------------------------------ project

def read_project(project_path: Path) -> dict:
    try:
        return json.loads(Path(project_path).read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ProxyError(f"Project not found: {project_path}") from exc
    except (OSError, UnicodeDecodeError) as exc:
        raise ProxyError(f"Cannot read {project_path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise ProxyError(
            f"{Path(project_path).name} is not a valid EffectCraft project (bad JSON at line {exc.lineno})."
        ) from exc


def footage_clips(project: dict) -> list[Clip]:
    clips: list[Clip] = []
    for key, item in (project.get("items") or {}).items():
        kind = item.get("kind") or {}
        if kind.get("type") != "Footage":
            continue
        if kind.get("kind") not in ("Video", "Image", "Image Sequence"):
            continue
        path = kind.get("path") or ""
        if not path:
            continue
        duration_ticks = kind.get("duration") or 0
        clips.append(Clip(
            item_id=int(key),
            name=item.get("name") or Path(path).name,
            path=path,
            width=int(kind.get("width") or 0),
            height=int(kind.get("height") or 0),
            duration=duration_ticks / TICKS_PER_SECOND if duration_ticks else 0.0,
            kind=kind,
        ))
    clips.sort(key=lambda c: c.item_id)
    return clips


def proxy_descriptor(clip: Clip, proxy_path: str, width: int, height: int) -> dict:
    """Build the JSON EffectCraft expects for a footage proxy.

    Same metadata as the original clip, with the path and pixel size swapped
    (the proxy has the same duration, frame rate and audio).
    """
    footage = dict(clip.kind)
    footage.pop("type", None)  # the proxy footage object has no `type` key
    footage["path"] = proxy_path
    footage["width"] = int(width)
    footage["height"] = int(height)
    footage["codec"] = footage.get("codec") or "H.264"
    footage["missing"] = False
    return {"footage": footage, "enabled": True}


def apply_proxies(project: dict, mapping: dict[int, tuple[str, int, int]]) -> int:
    """Set and enable a proxy on each item. Returns how many were enabled."""
    items = project.get("items") or {}
    enabled = 0
    for item_id, (proxy_path, width, height) in mapping.items():
        item = items.get(str(item_id))
        if not item:
            continue
        kind = item.get("kind") or {}
        if kind.get("type") != "Footage":
            continue
        clip = Clip(item_id, item.get("name") or "", kind.get("path") or "",
                    int(kind.get("width") or 0), int(kind.get("height") or 0), 0.0, kind)
        item["proxy"] = proxy_descriptor(clip, proxy_path, width, height)
        enabled += 1
    return enabled


def count_enabled(project: dict) -> int:
    count = 0
    for item in (project.get("items") or {}).values():
        if (item.get("kind") or {}).get("type") != "Footage":
            continue
        if (item.get("proxy") or {}).get("enabled"):
            count += 1
    return count


def _backup_path(project_path: Path) -> Path:
    """A timestamped backup path that never overwrites an earlier backup."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    candidate = project_path.with_name(f"{project_path.name}.bak-{stamp}")
    if not candidate.exists():
        return candidate
    counter = 2
    while True:
        candidate = project_path.with_name(f"{project_path.name}.bak-{stamp}-{counter}")
        if not candidate.exists():
            return candidate
        counter += 1


def save_project(project_path: Path, project: dict, backup: bool = True) -> Path | None:
    """Write the project back, keeping its original indentation style.

    Returns the backup path, if one was made.
    """
    project_path = Path(project_path)
    raw = project_path.read_text(encoding="utf-8")
    pretty = "\n" in raw.strip()
    backup_path = None
    if backup:
        backup_path = _backup_path(project_path)
        shutil.copy2(project_path, backup_path)

    text = json.dumps(project, indent=2 if pretty else None, ensure_ascii=False)
    if pretty:
        text += "\n"
    tmp = project_path.with_name(project_path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, project_path)
    return backup_path


# ------------------------------------------------------------------ removal

def _deletable(path: Path, root: Path) -> bool:
    """Only delete proxy files that live under the app's proxy folder."""
    try:
        resolved = path.resolve()
        root_resolved = root.resolve()
    except OSError:
        return False
    if resolved != root_resolved and root_resolved not in resolved.parents:
        return False
    if resolved.suffix.lower() not in (".mov", ".mp4"):
        return False
    return ".proxy." in resolved.name.lower()


def remove_proxies(
    project_path: str | os.PathLike[str],
    delete_files: bool = False,
    detach: bool = False,
    proxy_root: Path | None = None,
    log: Log = print,
) -> RemovalResult:
    """Turn proxies off (or unlink them) and optionally delete the files.

    delete_files only removes files inside the app's own proxy folder whose
    names end in ``.proxy.mov``/``.proxy.mp4``, so nothing else is ever touched.
    """
    project_path = Path(project_path).expanduser()
    project = read_project(project_path)
    root = Path(proxy_root) if proxy_root else default_proxy_root()

    entries: list[tuple[dict, dict]] = []
    for item in (project.get("items") or {}).values():
        if (item.get("kind") or {}).get("type") != "Footage":
            continue
        proxy = item.get("proxy")
        if isinstance(proxy, dict):
            entries.append((item, proxy))

    if not entries:
        raise ProxyError("This project has no proxies to remove.")

    paths: list[Path] = []
    for item, proxy in entries:
        raw = (proxy.get("footage") or {}).get("path") or ""
        if raw:
            paths.append(Path(raw))
        if detach:
            item.pop("proxy", None)
        else:
            proxy["enabled"] = False

    result = RemovalResult(clips=len(entries))
    result.backup = save_project(project_path, project)
    if result.backup:
        log(f"backup: {result.backup}")

    if delete_files:
        deleted_dirs: set[Path] = set()
        for path in paths:
            try:
                key = path.resolve()
            except OSError:
                continue
            if key in deleted_dirs:
                continue
            if not key.exists():
                continue
            if not _deletable(key, root):
                log(f"kept (outside the proxy folder): {key}")
                continue
            try:
                size = key.stat().st_size
                key.unlink()
            except OSError as exc:
                log(f"could not delete {key}: {exc}")
                continue
            result.files_deleted += 1
            result.bytes_freed += size
            deleted_dirs.add(key)
            log(f"deleted {key.name}")

        parents = {p.parent for p in paths}
        try:
            root_resolved = root.resolve()
        except OSError:
            root_resolved = root
        for parent in parents:
            try:
                resolved = parent.resolve()
            except OSError:
                continue
            if resolved != root_resolved and root_resolved not in resolved.parents:
                continue  # never tidy up folders outside our own proxy root
            try:
                parent.rmdir()  # only succeeds when empty
            except OSError:
                pass

    return result


def has_proxies(project: dict) -> int:
    """How many footage items carry a proxy (enabled or not)."""
    count = 0
    for item in (project.get("items") or {}).values():
        if (item.get("kind") or {}).get("type") != "Footage":
            continue
        if isinstance(item.get("proxy"), dict):
            count += 1
    return count


# ------------------------------------------------------------------ ffmpeg

def find_ffmpeg() -> str:
    """Locate ffmpeg: explicit env var, PATH, common spots, bundled module."""
    env = os.environ.get("EFFECTCRAFT_FFMPEG")
    if env and Path(env).exists():
        return env
    found = shutil.which("ffmpeg")
    if found:
        return found
    candidates = [
        r"C:\ffmpeg\bin\ffmpeg.exe",
        "/opt/homebrew/bin/ffmpeg",
        "/usr/local/bin/ffmpeg",
        "/usr/bin/ffmpeg",
    ]
    for c in candidates:
        if Path(c).exists():
            return c
    try:  # optional dependency that ships a static ffmpeg
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:  # noqa: BLE001 - any failure means "not available"
        pass
    raise ProxyError(
        "ffmpeg was not found.\n\n"
        "Install it, or run `pip install imageio-ffmpeg` to use a bundled copy.\n"
        "  Windows: winget install Gyan.FFmpeg\n"
        "  macOS:   brew install ffmpeg\n"
        "  Linux:   sudo apt install ffmpeg  (or your package manager)"
    )


def find_ffprobe() -> str | None:
    found = shutil.which("ffprobe")
    if found:
        return found
    env = os.environ.get("EFFECTCRAFT_FFPROBE")
    if env and Path(env).exists():
        return env
    return None


def probe_width(path: Path) -> int | None:
    ffprobe = find_ffprobe()
    if not ffprobe:
        return None
    try:
        out = subprocess.run(
            [ffprobe, "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=width", "-of", "csv=p=0", str(path)],
            capture_output=True, text=True, timeout=30,
        )
        return int(out.stdout.strip().split(",")[0] or 0) or None
    except (ValueError, OSError, subprocess.SubprocessError):
        return None


def encode_proxy(
    src: Path,
    dst: Path,
    width: int,
    height: int,
    duration: float,
    ffmpeg: str,
    on_fraction: Callable[[float], None] | None = None,
    should_stop: StopCheck | None = None,
) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg, "-hide_banner", "-nostdin", "-v", "error", "-y",
        "-i", str(src),
        "-map", "0:v:0", "-map", "0:a?",
        "-vf", f"scale={width}:{height}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-c:a", "aac", "-b:a", "160k",
        "-movflags", "+faststart",
        "-progress", "pipe:1", "-nostats",
        str(dst),
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    tail: list[str] = []
    assert proc.stdout is not None
    try:
        for line in proc.stdout:
            if should_stop and should_stop():
                proc.kill()
                raise ProxyError("Stopped.")
            line = line.strip()
            if line.startswith("out_time_us=") and on_fraction and duration > 0:
                try:
                    us = int(line.split("=", 1)[1] or 0)
                except ValueError:
                    us = 0
                on_fraction(min(1.0, us / (duration * 1e6)))
            elif line and not line.startswith((
                "frame=", "fps=", "bitrate=", "total_size=", "out_time=",
                "out_time_ms=", "dup_frames=", "drop_frames=", "speed=", "progress=",
            )):
                tail.append(line)
                tail = tail[-8:]
    finally:
        code = proc.wait()
    if code != 0:
        detail = "\n".join(tail) or f"ffmpeg exited with code {code}"
        raise ProxyError(f"Could not encode {src.name}:\n{detail}")


# ------------------------------------------------------------------ pipeline

def make_proxies(
    project_path: str | os.PathLike[str],
    width: int = 480,
    proxy_root: Path | None = None,
    log: Log = print,
    progress: Progress | None = None,
    should_stop: StopCheck | None = None,
) -> Result:
    if width < 160:
        raise ProxyError("Proxy width must be at least 160 pixels.")

    project_path = Path(project_path).expanduser()
    project = read_project(project_path)
    clips = footage_clips(project)
    if not clips:
        raise ProxyError("No video footage found in this project.")

    ffmpeg = find_ffmpeg()
    result = Result(proxy_dir=proxy_dir_for(project_path, proxy_root))
    result.proxy_dir.mkdir(parents=True, exist_ok=True)
    log(f"Proxies: {result.proxy_dir}")

    todo: list[tuple[Clip, Path, int, int]] = []
    for clip in clips:
        if not Path(clip.path).exists():
            result.missing_sources.append(clip.name)
            log(f"missing source: {clip.path}")
            continue
        out = result.proxy_dir / proxy_filename(clip)
        w, h = fit_size(clip.width, clip.height, width)
        if out.exists() and out.stat().st_size > 0:
            existing = probe_width(out)
            fresh = out.stat().st_mtime >= Path(clip.path).stat().st_mtime
            if fresh and (existing is None or existing == w):
                result.reused += 1
                log(f"up to date: {out.name}")
                continue
        todo.append((clip, out, w, h))

    for index, (clip, out, w, h) in enumerate(todo):
        if should_stop and should_stop():
            raise ProxyError("Stopped.")
        if progress:
            progress(int(index / max(1, len(todo)) * 90), f"Encoding {clip.name}")
        log(f"encoding {clip.name} -> {out.name} ({w}x{h})")

        def fraction(frac: float, i: int = index) -> None:
            if progress:
                overall = (i + frac) / max(1, len(todo))
                progress(int(overall * 90), f"Encoding {clip.name}")

        encode_proxy(Path(clip.path), out, w, h, clip.duration, ffmpeg,
                     on_fraction=fraction, should_stop=should_stop)
        result.encoded += 1

    if progress:
        progress(92, "Writing proxies into the project")

    mapping: dict[int, tuple[str, int, int]] = {}
    for clip in clips:
        out = result.proxy_dir / proxy_filename(clip)
        if out.exists() and out.stat().st_size > 0:
            w, h = fit_size(clip.width, clip.height, width)
            mapping[clip.item_id] = (str(out), w, h)
        else:
            result.missing_proxies.append(clip.name)

    result.enabled = apply_proxies(project, mapping)
    checksum = count_enabled(project)
    if checksum != result.enabled:
        raise ProxyError("Proxies were written but the project could not be updated.")

    result.backup = save_project(project_path, project)
    if result.backup:
        log(f"backup: {result.backup}")

    if progress:
        progress(100, "Done")
    return result
