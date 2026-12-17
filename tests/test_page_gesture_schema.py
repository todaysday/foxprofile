import pytest
from pydantic import TypeAdapter, ValidationError

from src.api.schemas.page import GestureRequest

_GESTURE = TypeAdapter(GestureRequest)


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        (
            {"kind": "wheel", "x": 1, "y": 2, "deltaX": -3, "deltaY": 4},
            {"kind": "wheel", "x": 1, "y": 2, "delta_x": -3, "delta_y": 4},
        ),
        (
            {"kind": "drag", "x": 1, "y": 2, "endX": 3, "endY": 4},
            {"kind": "drag", "x": 1, "y": 2, "end_x": 3, "end_y": 4},
        ),
    ],
)
def test_gesture_payloads_are_discriminated(payload, expected):
    assert _GESTURE.validate_python(payload).model_dump() == expected


@pytest.mark.parametrize(
    "payload",
    [
        {"kind": "wheel", "x": -1, "y": 0, "deltaX": 0, "deltaY": 1},
        {"kind": "wheel", "x": 0, "y": 0, "deltaX": 0, "deltaY": 10001},
        {"kind": "wheel", "x": 0, "y": 0, "deltaX": float("nan"), "deltaY": 0},
        {"kind": "drag", "x": 0, "y": 0, "endX": float("inf"), "endY": 1},
        {"kind": "pinch", "x": 0, "y": 0},
    ],
)
def test_gesture_payloads_reject_invalid_values(payload):
    with pytest.raises(ValidationError):
        _GESTURE.validate_python(payload)
