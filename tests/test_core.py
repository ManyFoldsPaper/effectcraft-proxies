import json
from pathlib import Path

import pytest

from effectcraft_proxies import core


TICKS = core.TICKS_PER_SECOND


def make_project(**overrides):
    clip_kind = {
        "type": "Footage",
        "path": "/media/clip.MOV",
        "kind": "Video",
        "width": 1920,
        "height": 1080,
        "pixel_aspect": 1.0,
        "frame_rate": {"num": 24000, "den": 1001},
        "native_rate": None,
        "duration": 2 * TICKS,
        "has_video": True,
        "has_audio": True,
        "alpha": "Ignore",
        "premul_color": [0.0, 0.0, 0.0],
        "loop_count": 1,
        "codec": "H.264",
        "missing": False,
        "color_profile": "Rec709",
    }
    project = {
        "savedBy": "0.25.1",
        "schema": 2,
        "items": {
            "1": {
                "id": 1,
                "name": "Comp 1",
                "kind": {"type": "Comp", "width": 1080, "height": 1920,
                         "duration": 2 * TICKS, "layers": []},
            },
            "2": {
                "id": 2,
                "name": "clip.MOV",
                "kind": clip_kind,
            },
        },
    }
    project.update(overrides)
    return project


def write_project(tmp_path, project, pretty=True):
    path = tmp_path / "project.ecproj"
    path.write_text(json.dumps(project, indent=2 if pretty else None), encoding="utf-8")
    return path


def test_fit_size_keeps_aspect_and_even_numbers():
    assert core.fit_size(1920, 1080, 480) == (480, 270)
    assert core.fit_size(1280, 800, 640) == (640, 400)
    assert core.fit_size(1080, 1920, 480) == (480, 854)
    assert core.fit_size(0, 0, 480) == (480, 480)


def test_slugify():
    assert core.slugify("laptop edit") == "laptop-edit"
    assert core.slugify("DroidNix Trailer") == "droidnix-trailer"
    assert core.slugify("!!!") == "project"


def test_footage_clips_skips_comps():
    clips = core.footage_clips(make_project())
    assert [c.item_id for c in clips] == [2]
    assert clips[0].width == 1920
    assert clips[0].duration == pytest.approx(2.0)


def test_proxy_descriptor_shape():
    clip = core.footage_clips(make_project())[0]
    desc = core.proxy_descriptor(clip, "/proxies/clip.proxy.mov", 480, 270)

    assert desc["enabled"] is True
    footage = desc["footage"]
    assert "type" not in footage
    assert footage["path"] == "/proxies/clip.proxy.mov"
    assert (footage["width"], footage["height"]) == (480, 270)
    assert footage["duration"] == clip.kind["duration"]
    assert footage["frame_rate"] == clip.kind["frame_rate"]


def test_apply_proxies_sets_enabled():
    project = make_project()
    count = core.apply_proxies(project, {2: ("/p/x.mov", 480, 270)})
    assert count == 1
    assert core.count_enabled(project) == 1
    assert project["items"]["2"]["proxy"]["footage"]["path"] == "/p/x.mov"


def test_apply_proxies_ignores_comps():
    project = make_project()
    assert core.apply_proxies(project, {1: ("/p/x.mov", 480, 270)}) == 0


def test_save_project_pretty(tmp_path):
    project = make_project()
    path = write_project(tmp_path, project, pretty=True)
    backup = core.save_project(path, project)
    text = path.read_text(encoding="utf-8")
    assert "\n  " in text and text.endswith("\n")
    assert backup is not None and backup.exists()
    assert json.loads(text)["savedBy"] == "0.25.1"


def test_save_project_compact(tmp_path):
    project = make_project()
    path = write_project(tmp_path, project, pretty=False)
    core.save_project(path, project)
    text = path.read_text(encoding="utf-8")
    assert "\n" not in text.strip()
    assert json.loads(text)["schema"] == 2


def test_make_proxies_end_to_end(tmp_path, monkeypatch):
    project = make_project()
    source = tmp_path / "clip.MOV"
    source.write_bytes(b"not really a video")
    project["items"]["2"]["kind"]["path"] = str(source)

    path = write_project(tmp_path, project)
    proxies = tmp_path / "proxies"

    monkeypatch.setattr(core, "find_ffmpeg", lambda: "ffmpeg")
    monkeypatch.setattr(core, "probe_width", lambda p: None)

    def fake_encode(src, dst, width, height, duration, ffmpeg, **kwargs):
        Path(dst).parent.mkdir(parents=True, exist_ok=True)
        Path(dst).write_bytes(b"proxy")

    monkeypatch.setattr(core, "encode_proxy", fake_encode)

    result = core.make_proxies(
        path, width=480, proxy_root=proxies, log=lambda line: None,
    )

    assert result.encoded == 1
    assert result.enabled == 1
    assert result.proxy_dir == proxies / "project"

    data = json.loads(path.read_text(encoding="utf-8"))
    proxy = data["items"]["2"]["proxy"]
    assert proxy["enabled"] is True
    assert proxy["footage"]["width"] == 480
    assert proxy["footage"]["height"] == 270
    assert Path(proxy["footage"]["path"]).exists()


def test_make_proxies_reuses_existing(tmp_path, monkeypatch):
    project = make_project()
    source = tmp_path / "clip.MOV"
    source.write_bytes(b"x")
    project["items"]["2"]["kind"]["path"] = str(source)

    path = write_project(tmp_path, project)
    proxies = tmp_path / "proxies"
    out = proxies / "project" / "clip.proxy.mov"
    out.parent.mkdir(parents=True)
    out.write_bytes(b"proxy")

    monkeypatch.setattr(core, "find_ffmpeg", lambda: "ffmpeg")
    monkeypatch.setattr(core, "probe_width", lambda p: 480)

    def boom(*args, **kwargs):
        raise AssertionError("should not encode")

    monkeypatch.setattr(core, "encode_proxy", boom)

    result = core.make_proxies(path, width=480, proxy_root=proxies, log=lambda line: None)
    assert result.reused == 1
    assert result.encoded == 0
    assert result.enabled == 1


def test_make_proxies_reports_missing_sources(tmp_path, monkeypatch):
    project = make_project()
    project["items"]["2"]["kind"]["path"] = str(tmp_path / "gone.MOV")
    path = write_project(tmp_path, project)

    monkeypatch.setattr(core, "find_ffmpeg", lambda: "ffmpeg")

    result = core.make_proxies(path, width=480, proxy_root=tmp_path / "p", log=lambda s: None)
    assert result.missing_sources == ["clip.MOV"]
    assert result.enabled == 0
