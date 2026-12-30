import zipfile

from nfile.batch_rename import compute_renamed_name
from nfile.ops.archive import compress_paths_sync, extract_archive_sync, is_archive
from nfile.properties import compute_checksums


def test_batch_rename_preserves_extension():
    assert compute_renamed_name("photo old.jpg", 0, find="old", replace="new", add_number=True, case_mode="upper") == "PHOTO NEW_01.jpg"
    assert compute_renamed_name("Folder A", 2, prefix="pre_", add_number=True, is_dir=True) == "pre_Folder A_03"


def test_archive_roundtrip_and_checksums(tmp_path):
    src = tmp_path / "hello.txt"
    src.write_text("NOS nfile test", encoding="utf-8")

    md5, sha1, sha256 = compute_checksums(str(src))
    assert len(md5) == 32 and len(sha1) == 40 and len(sha256) == 64

    zpath = tmp_path / "test.zip"
    assert is_archive(str(zpath))
    assert not is_archive(str(src))

    compress_paths_sync([str(src)], str(zpath), "zip")
    out_dir = tmp_path / "extracted"
    extract_archive_sync(str(zpath), str(out_dir))
    assert (out_dir / "hello.txt").read_text(encoding="utf-8") == "NOS nfile test"
