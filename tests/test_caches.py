import numpy as np

from tum_bag_gui.bag.frame_index import DecodedFrameCache, ImageFrameRecord, PayloadCache


def test_image_frame_payload_is_optional_metadata():
    record = ImageFrameRecord(0, 1.0, 1.0, "/image", "sensor_msgs/msg/Image")
    assert record.serialized_data is None
    assert not hasattr(record, "message_position")


def test_payload_cache_obeys_byte_limit():
    cache = PayloadCache(5)
    assert cache.put(0, b"123")
    assert cache.put(1, b"456")
    assert cache.get(0) is None
    assert cache.get(1) == b"456"
    assert cache.total_bytes == 3
    assert not cache.put(2, b"123456")


def test_decoded_cache_has_independent_item_and_byte_limits():
    cache = DecodedFrameCache(max_items=2, max_bytes=20)
    cache.put(0, np.zeros((2, 2), dtype=np.uint8))
    cache.put(1, np.ones((2, 2), dtype=np.uint8))
    cache.put(2, np.full((2, 2), 2, dtype=np.uint8))
    assert cache.get(0) is None
    assert cache.get(2) is not None
