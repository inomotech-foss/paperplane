import importlib

from plane_mcp import attachments


def test_upload_limit_follows_file_size_limit(monkeypatch):
    monkeypatch.setenv("FILE_SIZE_LIMIT", str(10 * 1024 * 1024))
    try:
        assert importlib.reload(attachments).UPLOAD_SIZE_LIMIT == 10 * 1024 * 1024
    finally:
        monkeypatch.delenv("FILE_SIZE_LIMIT")
        importlib.reload(attachments)


def test_upload_limit_defaults_to_5_mib(monkeypatch):
    monkeypatch.delenv("FILE_SIZE_LIMIT", raising=False)
    assert importlib.reload(attachments).UPLOAD_SIZE_LIMIT == 5 * 1024 * 1024
