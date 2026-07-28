from cartel_grabber.downloader import DownloadResult
from cartel_grabber.history import History


def _result(**kwargs) -> DownloadResult:
    base = dict(url="https://example.com/v/1", ok=True, title="Тестовое видео",
                filepath="", filesize=1024, quality="1080p", extractor="Example")
    base.update(kwargs)
    return DownloadResult(**base)


def test_record_and_read_back(tmp_path):
    history = History(path=tmp_path / "h.db")
    history.record(_result())
    rows = history.recent()
    assert len(rows) == 1
    assert rows[0].title == "Тестовое видео"
    assert rows[0].ok is True


def test_recent_is_newest_first(tmp_path):
    history = History(path=tmp_path / "h.db")
    for i in range(3):
        history.record(_result(title=f"видео {i}"))
    titles = [r.title for r in history.recent()]
    assert titles == ["видео 2", "видео 1", "видео 0"]


def test_only_ok_filter(tmp_path):
    history = History(path=tmp_path / "h.db")
    history.record(_result())
    history.record(_result(ok=False, error="404", title="битое"))
    assert len(history.recent()) == 2
    assert len(history.recent(only_ok=True)) == 1


def test_search_matches_title_and_url(tmp_path):
    history = History(path=tmp_path / "h.db")
    history.record(_result(title="кино про кота"))
    history.record(_result(title="лекция", url="https://example.com/cat-lecture"))
    assert len(history.search("кот")) == 1
    assert len(history.search("cat")) == 1


def test_stats_counts_bytes_and_failures(tmp_path):
    history = History(path=tmp_path / "h.db")
    history.record(_result(filesize=100))
    history.record(_result(filesize=200))
    history.record(_result(ok=False, filesize=0, error="нет доступа"))
    stats = history.stats()
    assert stats == {"total": 3, "ok": 2, "failed": 1, "bytes": 300}


def test_clear_empties_table(tmp_path):
    history = History(path=tmp_path / "h.db")
    history.record(_result())
    assert history.clear() == 1
    assert history.recent() == []


def test_exists_flag_tracks_real_file(tmp_path):
    target = tmp_path / "video.mp4"
    target.write_bytes(b"x")
    history = History(path=tmp_path / "h.db")
    history.record(_result(filepath=str(target)))
    history.record(_result(filepath=str(tmp_path / "gone.mp4")))
    rows = history.recent()
    assert rows[1].exists is True
    assert rows[0].exists is False
