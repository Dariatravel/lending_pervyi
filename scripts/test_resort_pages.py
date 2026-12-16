import os
from unittest.mock import patch
import pytest
import resort_pages as pages


def test_routes(tmp_path, monkeypatch):
    monkeypatch.setattr(pages, "ROOT", tmp_path)
    entries = [dict(id=i, tags=["pool"] if i else []) for i in range(3)]
    assert "pool" in pages.plan("test",entries)[2]
    entries.pop()
    assert pages.plan("test",entries)[1]["pool"].endswith("#pool")
    manual = tmp_path/"podborki/test-s-basseynom/index.html"
    manual.parent.mkdir(parents=True)
    manual.write_text("ручная")
    with pytest.raises(ValueError):
        pages.plan("test",entries)
    manual.write_text(pages.MARK)
    assert pages.plan("test",entries[:1])[0]["pool"] == []


def test_rollback(tmp_path, monkeypatch):
    monkeypatch.setattr(pages, "ROOT", tmp_path)
    a,b = tmp_path/"a",tmp_path/"b"
    a.write_text("old")
    replace = os.replace
    def fail(src,dst):
        if dst == b:
            raise OSError()
        replace(src,dst)
    files = {a:"new",b:"new"}
    with patch.object(os,"replace",fail), pytest.raises(OSError):
        pages.publish(files)
    assert a.read_text()=="old" and not b.exists()
    pages.publish(files)
    with patch.object(os,"replace",side_effect=AssertionError):
        pages.publish(files)
