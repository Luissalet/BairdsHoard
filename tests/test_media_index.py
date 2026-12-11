"""The current directory decides which indexed media still exist."""

import json
import subprocess

import pytest
from fastapi.testclient import TestClient

from baird_hoard import media
from baird_hoard.config import Config
from baird_hoard.main import create_app


@pytest.fixture
def library_client(tmp_path):
    profile = tmp_path / "profile"
    folder = profile / "media"
    folder.mkdir(parents=True)
    config = Config(data_dir=profile, port=17698, data_dir_configured=True, isolated_instance=True,
                    background=False)
    records = {"present.png": {"origin": "snapshot", "width": 12},
               "present.mp4": {"origin": "recording", "duration": 1.5},
               "missing.mp4": {"origin": "recording", "duration": 2},
               "removed.mp4": {"origin": "recording", "duration": 3}}
    config.index_path.write_text(json.dumps(records), encoding="utf-8")
    for name in ("present.png", "present.mp4", "removed.mp4"):
        (folder / name).write_bytes(b"synthetic media")
    app = create_app(config)
    with TestClient(app, base_url="http://127.0.0.1:17698", client=("127.0.0.1", 50000)) as client:
        (folder / "removed.mp4").unlink()
        yield client, config.index_path, {name: records[name] for name in ("present.png", "present.mp4")}


@pytest.mark.parametrize("through_agent", [False, True])
def test_listing_prunes_missing_media_across_filters(library_client, through_agent):
    client, index, expected = library_client
    if through_agent:
        token = client.app.state.services.token
        response = client.post("/api/agent/call", headers={"Authorization": f"Bearer {token}"},
                               json={"name": "media_list", "arguments": {"kind": "image", "limit": 1}})
    else:
        response = client.get("/api/media", params={"kind": "image", "limit": 1})

    assert [item["name"] for item in response.raise_for_status().json()["items"]] == ["present.png"]
    assert json.loads(index.read_text(encoding="utf-8")) == expected


@pytest.mark.parametrize("renamed, expected_status", [(True, 404), (False, 500)])
def test_thumbnail_distinguishes_rename_during_decode_from_bad_media(library_client, monkeypatch, renamed, expected_status):
    client, _, _ = library_client
    library = client.app.state.services.library
    monkeypatch.setattr(library, "ffmpeg", "ffmpeg")

    def decode(args, **kwargs):
        if renamed:
            library.rename("present.mp4", "renamed.mp4")
        return subprocess.CompletedProcess(args, 1, stderr=b"Cannot read input")

    monkeypatch.setattr(library, "_run", decode)
    response = client.get("/api/thumb/present.mp4")
    assert response.status_code == expected_status
    assert response.json()["code"] == ("not_found" if renamed else "failed")


def test_illustrated_guide_escapes_notes_and_keeps_milliseconds(library_client, monkeypatch):
    from baird_hoard.document_review import original_view
    from baird_hoard.recording_search import Report
    from threading import Event

    client, index, _ = library_client
    folder = index.parent / "media"
    monkeypatch.setattr(media.Library, "frame_jpeg", lambda *args, **kwargs: b"frame")
    body = {"title": "<script>", "steps": [{"seconds": 1.202, "note": "Segundo"},
                                          {"seconds": 0.125, "note": "<b>Primero</b>"}]}
    response = client.post("/api/media/present.mp4/guide", json=body)
    assert response.status_code == 200, response.text
    path = folder / response.json()["name"]
    html = path.read_text(encoding="utf-8")
    assert "<script>" not in html and "&lt;b&gt;" in html and "present.mp4#t=0.125" in html
    assert original_view(path)["stamps"] == ["00:00.125", "00:01.202"]
    parsed = Report.read(path, Event())
    assert parsed.source == "present.mp4" and parsed.frames == [(0.125, "<b>Primero</b>"), (1.202, "Segundo")]


def test_guide_failure_leaves_no_document(library_client, monkeypatch):
    client, index, _ = library_client
    folder = index.parent / "media"

    def decode(self, path, side, *, at_seconds):
        if at_seconds:
            raise media.BairdError("failed", "Unreadable frame")
        return b"frame"

    monkeypatch.setattr(media.Library, "frame_jpeg", decode)
    for t in (0, 0.0001, 1, -1):
        response = client.post("/api/media/present.mp4/guide", json={"steps": [{"seconds": 0}, {"seconds": t}]})
        assert response.status_code >= 400
    assert not list(folder.glob("*.html")) and not list(folder.glob(".baird-guide-*"))


def test_listing_retries_pruning_after_an_index_write_failure(library_client, monkeypatch):
    client, index, expected = library_client
    original = index.read_bytes()

    def deny_write(*args, **kwargs):
        raise PermissionError("index is temporarily unavailable")

    with monkeypatch.context() as patch:
        patch.setattr(media, "write_json_atomic", deny_write)
        response = client.get("/api/media")
        assert {item["name"] for item in response.raise_for_status().json()["items"]} == set(expected)
        assert index.read_bytes() == original

    client.get("/api/media").raise_for_status()
    assert json.loads(index.read_text(encoding="utf-8")) == expected
