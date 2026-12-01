import os

import pytest

pytest.importorskip("PyQt6.QtWidgets")

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication  # noqa: E402

from effectcraft_proxies.gui import Window, human_size  # noqa: E402

TICKS = 254_016_000_000


@pytest.fixture(scope="module")
def app():
    instance = QApplication.instance() or QApplication([])
    yield instance


def project_json(proxy=False):
    kind = {
        "type": "Footage",
        "path": "/media/clip.MOV",
        "kind": "Video",
        "width": 1920,
        "height": 1080,
        "pixel_aspect": 1.0,
        "frame_rate": {"num": 24000, "den": 1001},
        "duration": 2 * TICKS,
        "has_video": True,
        "has_audio": True,
        "codec": "H.264",
    }
    item = {"id": 2, "name": "clip.MOV", "kind": kind}
    if proxy:
        item["proxy"] = {
            "footage": {"path": "/proxies/clip.proxy.mov", "width": 480, "height": 270},
            "enabled": True,
        }
    return {
        "savedBy": "0.25.1",
        "schema": 2,
        "items": {
            "1": {
                "id": 1,
                "name": "Comp 1",
                "kind": {"type": "Comp", "width": 1080, "height": 1920,
                         "duration": 2 * TICKS, "layers": []},
            },
            "2": item,
        },
    }


def write(tmp_path, payload):
    import json

    path = tmp_path / "project.ecproj"
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path


def test_window_builds_and_summarises(app, tmp_path):
    path = write(tmp_path, project_json(proxy=True))
    window = Window(str(path))
    try:
        assert "1 clip(s)" in window.summary.text()
        assert "1 with a proxy" in window.summary.text()
        assert window.remove_btn.isEnabled()
        assert window.go.isEnabled()
    finally:
        window.close()


def test_window_handles_missing_file(app, tmp_path):
    window = Window(str(tmp_path / "nope.ecproj"))
    try:
        assert "does not exist" in window.summary.text()
    finally:
        window.close()


def test_window_renders_offscreen(app, tmp_path):
    path = write(tmp_path, project_json())
    window = Window(str(path))
    try:
        window.resize(720, 560)
        window.show()
        app.processEvents()
        pixmap = window.grab()
        assert not pixmap.isNull()
        assert pixmap.width() > 400
    finally:
        window.close()


def test_human_size():
    assert human_size(0) == "0 B"
    assert human_size(1023) == "1023 B"
    assert human_size(1024) == "1.0 KB"
    assert human_size(5 * 1024 * 1024) == "5.0 MB"
