import importlib.util

import cv2
import numpy as np
import pytest

from tum_bag_gui.bag.frame_index import ImageFrameRecord


pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("rclpy") is None or importlib.util.find_spec("sensor_msgs") is None,
    reason="ROS2 Python messages are unavailable",
)


def test_decodes_compressed_image():
    from rclpy.serialization import serialize_message
    from sensor_msgs.msg import CompressedImage

    from tum_bag_gui.bag.image_decoder import decode_image

    source = np.zeros((8, 12, 3), dtype=np.uint8)
    source[:, :, 1] = 200
    ok, encoded = cv2.imencode(".png", source)
    assert ok
    message = CompressedImage()
    message.format = "png"
    message.data = encoded.tobytes()
    record = ImageFrameRecord(0, 0.0, 0.0, "/image", "sensor_msgs/msg/CompressedImage")
    decoded = decode_image(record, bytes(serialize_message(message)))
    assert decoded.shape == source.shape
    np.testing.assert_array_equal(decoded, source)


@pytest.mark.parametrize(
    "encoding,dtype,step",
    [("mono8", np.uint8, 4), ("16UC1", np.uint16, 8)],
)
def test_decodes_supported_raw_images(encoding, dtype, step):
    from rclpy.serialization import serialize_message
    from sensor_msgs.msg import Image

    from tum_bag_gui.bag.image_decoder import decode_image

    values = np.arange(12, dtype=dtype).reshape(3, 4)
    message = Image()
    message.height = 3
    message.width = 4
    message.encoding = encoding
    message.is_bigendian = 0
    message.step = step
    message.data = values.tobytes()
    record = ImageFrameRecord(0, 0.0, 0.0, "/image", "sensor_msgs/msg/Image")
    decoded = decode_image(record, bytes(serialize_message(message)))
    assert decoded.shape == (3, 4, 3)
    assert decoded.dtype == np.uint8
