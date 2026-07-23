from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from tum_bag_gui.bag.custom_types import ImageTypeAdapter
from tum_bag_gui.bag.image_decoder import ImageDecodeError, decode_message


def compressed_adapter():
    return ImageTypeAdapter(
        message_type="camera_msgs/msg/Jpeg",
        payload_kind="compressed",
        data_field="data",
    )


@pytest.mark.parametrize(
    "scale,shape",
    [
        ("full", (24, 32, 3)),
        ("half", (12, 16, 3)),
        ("quarter", (6, 8, 3)),
    ],
)
def test_jpeg_preview_scales_during_decode(scale, shape):
    source = np.zeros((24, 32, 3), dtype=np.uint8)
    source[:, :, 1] = 180
    ok, encoded = cv2.imencode(".jpg", source)
    assert ok
    decoded = decode_message(
        SimpleNamespace(data=encoded.tobytes()),
        compressed_adapter(),
        preview_scale=scale,
    )
    assert decoded.shape == shape
    assert decoded.flags.c_contiguous


def test_non_jpeg_grayscale_preview_is_bgr_and_resized():
    source = np.arange(24 * 32, dtype=np.uint8).reshape(24, 32)
    ok, encoded = cv2.imencode(".png", source)
    assert ok
    decoded = decode_message(
        SimpleNamespace(data=encoded.tobytes()),
        compressed_adapter(),
        preview_scale="quarter",
    )
    assert decoded.shape == (6, 8, 3)


def test_invalid_preview_scale_is_rejected():
    with pytest.raises(ImageDecodeError, match="preview scale"):
        decode_message(
            SimpleNamespace(data=b"invalid"),
            compressed_adapter(),
            preview_scale="tiny",
        )
