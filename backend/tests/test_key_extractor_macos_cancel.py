import threading
from types import SimpleNamespace

from app.core.key_extractor_macos import MacOSKeyExtractor


def test_macos_accepts_startup_cancellation_before_accessing_process():
    # The shared startup caller supplies stop_event on both platforms.
    extractor = MacOSKeyExtractor.__new__(MacOSKeyExtractor)
    stop = threading.Event()
    stop.set()
    assert extractor.scan_memory_for_keys(123, stop_event=stop) == {}


def test_root_task_access_denial_reports_process_protection(monkeypatch, caplog, tmp_path):
    extractor = MacOSKeyExtractor.__new__(MacOSKeyExtractor)
    extractor._helper_path = tmp_path / "helper"
    extractor._helper_path.touch()
    monkeypatch.setattr("app.core.key_extractor_macos.os.geteuid", lambda: 0)
    monkeypatch.setattr(extractor, "collect_db_salts", lambda: {"message.db": "ab" * 16})
    monkeypatch.setattr(
        "app.core.key_extractor_macos.subprocess.run",
        lambda *args, **kwargs: SimpleNamespace(returncode=2, stderr="task_for_pid failed: kr=5", stdout=""),
    )

    assert extractor.scan_memory_for_keys(123) == {}
    assert "管理员权限下仍被系统拒绝" in caplog.text
