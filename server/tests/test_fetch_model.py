"""The model download pins each model to one commit (no network: download is faked)."""

import faster_whisper

from diary.worker import fetch_model


def test_each_model_is_downloaded_at_its_pinned_commit(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(faster_whisper, "download_model",
                        lambda name, output_dir, revision: calls.append((name, revision)))
    assert fetch_model.main([str(tmp_path), "small.en", "base.en"]) == 0
    assert calls == [("small.en", fetch_model.REVISIONS["small.en"]),
                     ("base.en", fetch_model.REVISIONS["base.en"])]


def test_a_model_without_a_pinned_commit_is_refused(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(faster_whisper, "download_model", lambda *a, **k: calls.append(a))
    assert fetch_model.main([str(tmp_path), "small.en", "large-v3"]) == 2
    assert calls == []
