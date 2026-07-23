from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from tum_bag_gui.bag.custom_types import (
    ImageTypeAdapter,
    ImageTypeRegistry,
    load_custom_image_types,
    resolve_field,
)
from tum_bag_gui.bag.image_decoder import ImageDecodeError, decode_message


HEADER = (
    "message_type\tpayload_kind\tdata_field\tencoding_field\twidth_field\t"
    "height_field\tstep_field\tbigendian_field\ttimestamp_field\ttimestamp_unit\t"
    "fixed_encoding\n"
)


def test_loads_raw_and_compressed_custom_type_mappings(tmp_path):
    path = tmp_path / "types.tsv"
    path.write_text(
        "# custom camera mappings\n"
        + HEADER
        + "camera_msgs/msg/Gray\traw\timage.data\t\timage.width\timage.height\t"
        "image.step\timage.bigendian\theader.stamp\t\tmono8\n"
        + "camera_msgs/msg/Jpeg\tcompressed\tjpeg\t\t\t\t\t\tcapture_time\tns\t\n",
        encoding="utf-8",
    )

    adapters = load_custom_image_types(path)
    registry = ImageTypeRegistry(adapters)

    assert registry.get("sensor_msgs/msg/Image").is_builtin
    assert registry.require("camera_msgs/msg/Gray").data_field == "image.data"
    assert registry.require("camera_msgs/msg/Jpeg").payload_kind == "compressed"
    assert set(registry.custom_types) == {"camera_msgs/msg/Gray", "camera_msgs/msg/Jpeg"}


def test_rejects_invalid_or_duplicate_mapping(tmp_path):
    invalid = tmp_path / "invalid.tsv"
    invalid.write_text(
        HEADER + "camera_msgs/msg/Gray\traw\tdata\t\twidth\t\t\t\t\t\tmono8\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="height_field"):
        load_custom_image_types(invalid)

    duplicate = tmp_path / "duplicate.tsv"
    row = "camera_msgs/msg/Jpeg\tcompressed\tdata\t\t\t\t\t\t\t\t\n"
    duplicate.write_text(HEADER + row + row, encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate message_type"):
        load_custom_image_types(duplicate)


def test_resolves_dotted_object_and_mapping_fields():
    value = SimpleNamespace(image={"metadata": SimpleNamespace(width=640)})
    assert resolve_field(value, "image.metadata.width") == 640
    with pytest.raises(AttributeError, match="image.height"):
        resolve_field(value, "image.height")


def test_decodes_custom_nested_mono8_with_row_padding():
    adapter = ImageTypeAdapter(
        message_type="camera_msgs/msg/Gray",
        payload_kind="raw",
        data_field="image.data",
        width_field="image.width",
        height_field="image.height",
        step_field="image.step",
        fixed_encoding="mono8",
    )
    rows = np.array([[0, 64, 128, 255, 9, 9], [255, 128, 64, 0, 9, 9]], dtype=np.uint8)
    message = SimpleNamespace(
        image=SimpleNamespace(data=rows.tobytes(), width=4, height=2, step=6)
    )

    decoded = decode_message(message, adapter)

    assert decoded.shape == (2, 4, 3)
    np.testing.assert_array_equal(decoded[:, :, 0], rows[:, :4])
    np.testing.assert_array_equal(decoded[:, :, 1], rows[:, :4])


def test_decodes_custom_compressed_grayscale():
    adapter = ImageTypeAdapter(
        message_type="camera_msgs/msg/Jpeg",
        payload_kind="compressed",
        data_field="frame.jpeg",
    )
    source = np.arange(48, dtype=np.uint8).reshape(6, 8)
    ok, encoded = cv2.imencode(".png", source)
    assert ok
    message = SimpleNamespace(frame=SimpleNamespace(jpeg=encoded.tobytes()))

    decoded = decode_message(message, adapter)

    assert decoded.shape == (6, 8, 3)
    np.testing.assert_array_equal(decoded[:, :, 0], source)


def test_custom_decoder_reports_bad_field_path():
    adapter = ImageTypeAdapter(
        message_type="camera_msgs/msg/Jpeg",
        payload_kind="compressed",
        data_field="missing.data",
    )
    with pytest.raises(ImageDecodeError, match="data_field"):
        decode_message(SimpleNamespace(), adapter)
