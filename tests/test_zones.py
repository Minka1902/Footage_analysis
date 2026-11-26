from footage_analysis.zones import ZoneMap

LEFT = {"name": "Left", "kind": "detect", "points": [[0, 0], [0.6, 0], [0.6, 1], [0, 1]]}
RIGHT = {"name": "Right", "kind": "detect", "points": [[0.4, 0], [1, 0], [1, 1], [0.4, 1]]}
HOLE = {"name": "Ignore 1", "kind": "ignore", "points": [[0, 0], [0.2, 0], [0.2, 0.2], [0, 0.2]]}


def test_overlapping_zones_and_ignore():
    zone_map = ZoneMap([LEFT, RIGHT, HOLE], 100, 50)
    assert zone_map.zones_at(10, 40) == [0]
    assert zone_map.zones_at(50, 25) == [0, 1]
    assert zone_map.zones_at(90, 25) == [1]
    assert zone_map.zones_at(5, 5) == []
    assert zone_map.is_ignored(5, 5)
    assert not zone_map.is_ignored(50, 25)


def test_out_of_frame_points_are_clamped():
    zone_map = ZoneMap([LEFT], 100, 50)
    assert zone_map.zones_at(-10, 500) == [0]


def test_watch_mask_excludes_ignore():
    zone_map = ZoneMap([LEFT, HOLE], 100, 50)
    assert zone_map.watch_mask[5, 5] == 0
    assert zone_map.watch_mask[40, 40] == 255
    assert zone_map.watch_mask[25, 90] == 0
