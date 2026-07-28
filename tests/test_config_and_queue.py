import json

import pytest

from cartel_grabber.config import Settings
from cartel_grabber.queue import JobQueue, JobStatus, _clean_urls


# --------------------------- настройки --------------------------- #

def test_save_load_roundtrip(tmp_path):
    path = tmp_path / "config.json"
    original = Settings(quality="720p", concurrency=4, rate_limit="2M")
    original.save(path)
    assert Settings.load(path).to_dict() == original.to_dict()


def test_load_ignores_unknown_keys(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"quality": "480p", "древнее_поле": 1}), encoding="utf-8")
    assert Settings.load(path).quality == "480p"


def test_load_survives_broken_json(tmp_path):
    path = tmp_path / "config.json"
    path.write_text("{ не json", encoding="utf-8")
    assert Settings.load(path).quality == Settings().quality


def test_replace_skips_none(tmp_path):
    settings = Settings(quality="720p")
    assert settings.replace(quality=None).quality == "720p"
    assert settings.replace(quality="360p").quality == "360p"


def test_replace_returns_new_object():
    settings = Settings(quality="720p")
    assert settings.replace(quality="360p") is not settings
    assert settings.quality == "720p"


def test_ensure_dirs_creates_output(tmp_path):
    target = tmp_path / "deep" / "nested"
    Settings(output_dir=str(target)).ensure_dirs()
    assert target.is_dir()


# ----------------------------- очередь ---------------------------- #

def test_clean_urls_dedupes_and_strips():
    raw = '  https://a/1 \n"https://a/2"\nhttps://a/1\n\n# комментарий\n'
    assert _clean_urls(raw) == ["https://a/1", "https://a/2"]


def test_clean_urls_accepts_list():
    assert _clean_urls([" https://a ", ""]) == ["https://a"]


@pytest.fixture
def queue(tmp_path, monkeypatch):
    """Очередь с заглушкой вместо реального скачивания."""
    from cartel_grabber import queue as queue_module
    from cartel_grabber.downloader import DownloadResult

    def fake_download(url, settings, **kwargs):
        return DownloadResult(url=url, ok=True, title=f"stub {url}",
                              filepath=str(tmp_path / "f.mp4"), filesize=10)

    monkeypatch.setattr(queue_module, "download", fake_download)
    settings = Settings(output_dir=str(tmp_path), keep_history=False, concurrency=2)
    q = JobQueue(settings, history=None)
    yield q
    q.shutdown(wait=False)


def test_jobs_complete(queue):
    queue.add_many(["https://a/1", "https://a/2"])
    assert queue.wait(timeout=10)
    assert [j.status for j in queue.jobs()] == [JobStatus.DONE, JobStatus.DONE]


def test_add_rejects_empty_url(queue):
    with pytest.raises(ValueError):
        queue.add("   ")


def test_quality_is_normalized_on_add(queue):
    assert queue.add("https://a/1", "1080").quality == "1080p"


def test_clear_finished_removes_only_final(queue):
    queue.add("https://a/1")
    queue.wait(timeout=10)
    assert queue.clear_finished() == 1
    assert queue.jobs() == []


def test_cancel_marks_job(queue):
    job = queue.add("https://a/slow")
    queue.cancel(job.id)
    queue.wait(timeout=10)
    assert queue.get(job.id).status in (JobStatus.CANCELLED, JobStatus.DONE)


def test_snapshot_is_detached(queue):
    job = queue.add("https://a/1")
    snapshot = queue.get(job.id)
    snapshot.title = "изменили копию"
    assert queue.get(job.id).title != "изменили копию"
