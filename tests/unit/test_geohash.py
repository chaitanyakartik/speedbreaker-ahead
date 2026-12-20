from sba.core.geo.geohash import cells_around, decode, decode_bbox, encode, gh6, gh7
from sba.core.ulid import is_ulid, ulid_from, ulid_time_ms


def test_known_vector():
    # The worked example on the Wikipedia "Geohash" article: 57.64911, 10.40744 -> u4pruydqqvj
    assert encode(57.64911, 10.40744, 11) == "u4pruydqqvj"


def test_round_trip_inside_cell():
    for lat, lon in [(12.9716, 77.5946), (-33.86, 151.21), (0.0, 0.0), (51.5, -0.12)]:
        for p in (6, 7):
            g = encode(lat, lon, p)
            lo, hi, wlo, whi = decode_bbox(g)
            assert lo <= lat <= hi and wlo <= lon <= whi
            assert encode(*decode(g), p) == g
    assert len(gh6(12.97, 77.59)) == 6 and len(gh7(12.97, 77.59)) == 7


def test_cells_around_interior_and_edges():
    g = gh6(12.9716, 77.5946)
    lat_lo, lat_hi, lon_lo, lon_hi = decode_bbox(g)
    mid = ((lat_lo + lat_hi) / 2, (lon_lo + lon_hi) / 2)
    assert cells_around(*mid, 20) == [g]
    # just inside the east edge: two cells
    east = cells_around(mid[0], lon_hi - 1e-6, 20)
    assert len(east) == 2 and g in east
    # just inside a corner: four cells
    corner = cells_around(lat_hi - 1e-6, lon_hi - 1e-6, 20)
    assert len(corner) == 4 and g in corner


def test_ulid_spec_example_time_prefix():
    # ULID spec README: timestamp 1469918176385 encodes to the time part 01ARYZ6S41
    u = ulid_from(1469918176385, bytes(10))
    assert u.startswith("01ARYZ6S41") and is_ulid(u) and len(u) == 26
    assert ulid_time_ms(u) == 1469918176385
    assert not is_ulid("not-a-ulid") and not is_ulid("8" + "0" * 25)
