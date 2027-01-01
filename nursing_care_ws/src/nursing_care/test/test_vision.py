from nursing_care.core.vision import (
    SLOT_COLORS,
    classify_medbox_hsv,
    expected_color,
    majority_color,
    rgb_to_hsv_h180,
    slot_index_for_x,
    verify_slot,
)


def test_rgb_to_hsv_and_classify_primary_colors():
    red = rgb_to_hsv_h180(200, 30, 30)
    blue = rgb_to_hsv_h180(30, 60, 200)
    green = rgb_to_hsv_h180(30, 180, 60)
    yellow = rgb_to_hsv_h180(230, 200, 30)
    assert classify_medbox_hsv(*red) == "red"
    assert classify_medbox_hsv(*blue) == "blue"
    assert classify_medbox_hsv(*green) == "green"
    assert classify_medbox_hsv(*yellow) == "yellow"


def test_gray_is_unknown():
    assert classify_medbox_hsv(*rgb_to_hsv_h180(120, 120, 120)) == "unknown"


def test_majority_vote():
    pixels = [rgb_to_hsv_h180(200, 30, 30)] * 5 + [rgb_to_hsv_h180(120, 120, 120)] * 3
    assert majority_color(pixels) == "red"
    assert majority_color([]) == "unknown"


def test_slot_mapping():
    assert SLOT_COLORS == ("red", "blue", "green", "yellow")
    assert slot_index_for_x(1.62) == 0
    assert slot_index_for_x(1.74) == 1
    assert slot_index_for_x(1.86) == 2
    assert slot_index_for_x(1.98) == 3
    assert expected_color(0) == "red"
    assert verify_slot(0, "red")
    assert not verify_slot(0, "blue")
