from nfile.desktop.layout import DesktopPositions, ORIGIN_X, ORIGIN_Y, next_free_slot, snap_to_grid


def test_desktop_positions_and_snap(tmp_path):
    p = tmp_path / "pos.json"
    dp = DesktopPositions(path=str(p))
    dp.set("file:a.txt", 120, 150)
    dp.snap = True
    dp.save()

    dp2 = DesktopPositions(path=str(p))
    assert dp2.get("file:a.txt") == (120, 150)
    assert dp2.snap is True

    s1 = next_free_slot(set(), 768, 1366)
    assert s1 == (ORIGIN_X, ORIGIN_Y)
    s2 = next_free_slot({s1}, 768, 1366)
    assert s2[0] == ORIGIN_X and s2[1] > ORIGIN_Y

    sx, sy = snap_to_grid(25, 50, 1366, 768)
    assert sx == ORIGIN_X and sy == ORIGIN_Y
