from nfile.utils import (
    format_mode,
    format_mtime,
    format_size,
    human_uri_display,
    natural_sort_key,
    unique_dest_name,
)


def test_natural_sort_order():
    items = ["file10.txt", "file2.txt", "File1.txt", "file20.txt"]
    assert sorted(items, key=natural_sort_key) == [
        "File1.txt",
        "file2.txt",
        "file10.txt",
        "file20.txt",
    ]


def test_format_size():
    assert format_size(0) == "0 B"
    assert format_size(512) == "512 B"
    assert format_size(1536) == "1.5 KB"
    assert format_size(12 * 1024 * 1024) == "12 MB"
    assert format_size(0, is_dir=True) == "—"
    assert format_size(0, is_dir=True, child_count=1) == "1 item"
    assert format_size(0, is_dir=True, child_count=5) == "5 items"


def test_format_mtime_and_mode():
    assert format_mtime(None) == "—"
    assert format_mtime(0) == "—"
    assert "2020" in format_mtime(1577836800)
    assert format_mode(None) == "—"
    assert format_mode(0o100644) == "-rw-r--r--"


def test_human_uri_display():
    assert human_uri_display("trash:///") == "Trash"
    assert human_uri_display("/etc/apt") == "/etc/apt"


def test_unique_dest_name():
    existing = {"report.pdf", "report (1).pdf", "backup.tar.gz"}
    assert unique_dest_name(existing, "notes.txt") == "notes.txt"
    assert unique_dest_name(existing, "report.pdf") == "report (2).pdf"
    assert unique_dest_name(existing, "backup.tar.gz") == "backup (1).tar.gz"
