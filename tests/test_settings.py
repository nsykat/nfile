from nfile.settings import Settings


def test_settings_roundtrip(tmp_path):
    cfg = tmp_path / "settings.json"
    s = Settings(path=str(cfg))
    assert s.get("click_mode") == "double"
    assert s.get("theme") == "nos-dark"

    s.set("view_mode", "list")
    s.set("icon_size", 80)

    s2 = Settings(path=str(cfg))
    assert s2.get("view_mode") == "list"
    assert s2.get("icon_size") == 80
