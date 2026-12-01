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


# ------------------------------------------------------------------ removal


def _proxied_project(tmp_path, monkeypatch):
    project = make_project()
    source = tmp_path / "clip.MOV"
    source.write_bytes(b"x")
    project["items"]["2"]["kind"]["path"] = str(source)
    project["items"]["2"]["proxy"] = {
        "footage": {"path": str(tmp_path / "proxies" / "project" / "clip.proxy.mov"),
                    "width": 480, "height": 270},
        "enabled": True,
    }
    path = write_project(tmp_path, project)
    return path, tmp_path / "proxies" / "project" / "clip.proxy.mov"


def test_has_proxies_counts_linked_items(tmp_path, monkeypatch):
    path, _ = _proxied_project(tmp_path, monkeypatch)
    project = core.read_project(path)
    assert core.has_proxies(project) == 1
    assert core.count_enabled(project) == 1


def test_remove_proxies_turns_off_and_keeps_file(tmp_path, monkeypatch):
    path, proxy_file = _proxied_project(tmp_path, monkeypatch)
    proxy_file.parent.mkdir(parents=True)
    proxy_file.write_bytes(b"proxy")

    result = core.remove_proxies(path, proxy_root=tmp_path / "proxies", log=lambda s: None)

    assert result.clips == 1
    assert result.files_deleted == 0
    assert proxy_file.exists()
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["items"]["2"]["proxy"]["enabled"] is False
    assert result.backup is not None and result.backup.exists()


def test_remove_proxies_deletes_files_inside_proxy_root(tmp_path, monkeypatch):
    path, proxy_file = _proxied_project(tmp_path, monkeypatch)
    proxy_file.parent.mkdir(parents=True)
    proxy_file.write_bytes(b"proxy-data")

    result = core.remove_proxies(
        path, delete_files=True, proxy_root=tmp_path / "proxies", log=lambda s: None,
    )

    assert result.files_deleted == 1
    assert result.bytes_freed == len(b"proxy-data")
    assert not proxy_file.exists()


def test_remove_proxies_never_deletes_outside_proxy_root(tmp_path, monkeypatch):
    path, proxy_file = _proxied_project(tmp_path, monkeypatch)
    outside = tmp_path / "important.proxy.mov"
    outside.write_bytes(b"keep me")
    project = core.read_project(path)
    project["items"]["2"]["proxy"]["footage"]["path"] = str(outside)
    path.write_text(json.dumps(project, indent=2), encoding="utf-8")

    result = core.remove_proxies(
        path, delete_files=True, proxy_root=tmp_path / "proxies", log=lambda s: None,
    )

    assert result.files_deleted == 0
    assert outside.exists()


def test_remove_proxies_detach(tmp_path, monkeypatch):
    path, _ = _proxied_project(tmp_path, monkeypatch)
    result = core.remove_proxies(path, detach=True, proxy_root=tmp_path / "p", log=lambda s: None)
    assert result.clips == 1
    data = json.loads(path.read_text(encoding="utf-8"))
    assert "proxy" not in data["items"]["2"]
    assert core.has_proxies(data) == 0


def test_remove_proxies_reports_when_there_are_none(tmp_path):
    project = make_project()
    path = write_project(tmp_path, project)
    with pytest.raises(core.ProxyError):
        core.remove_proxies(path, log=lambda s: None)


def test_remove_proxies_ignores_comps(tmp_path):
    project = make_project()
    project["items"]["1"]["proxy"] = {"footage": {"path": "/x"}, "enabled": True}
    path = write_project(tmp_path, project)
    with pytest.raises(core.ProxyError):
        core.remove_proxies(path, log=lambda s: None)


def test_backups_never_overwrite_each_other(tmp_path):
    project = make_project()
    path = write_project(tmp_path, project)
    first = core.save_project(path, project)
    second = core.save_project(path, project)
    assert first != second
    assert first.exists() and second.exists()


def test_remove_proxies_prunes_empty_proxy_folder(tmp_path, monkeypatch):
    path, proxy_file = _proxied_project(tmp_path, monkeypatch)
    proxy_file.parent.mkdir(parents=True)
    proxy_file.write_bytes(b"proxy")
    root = tmp_path / "proxies"

    core.remove_proxies(path, delete_files=True, proxy_root=root, log=lambda s: None)

    assert not proxy_file.exists()
    assert not proxy_file.parent.exists()
    assert root.exists()  # the shared root is kept for other projects
