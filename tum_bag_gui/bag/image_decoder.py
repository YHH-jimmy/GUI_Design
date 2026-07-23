import cv2
import numpy as np

from .custom_types import ImageTypeAdapter, ImageTypeRegistry, resolve_field
from .frame_index import ImageFrameRecord


class ImageDecodeError(RuntimeError):
    pass


def _deserialize(payload: bytes, message_type: str):
    from rclpy.serialization import deserialize_message
    from rosidl_runtime_py.utilities import get_message

    try:
        return deserialize_message(payload, get_message(message_type))
    except Exception as exc:
        raise ImageDecodeError(f"Unable to deserialize ROS message: {exc}") from exc


SUPPORTED_ENCODINGS = {"bgr8", "rgb8", "mono8", "bgra8", "rgba8", "16UC1", "mono16"}
PREVIEW_SCALES = {"full": 1, "half": 2, "quarter": 4}


def _scale_divisor(preview_scale: str) -> int:
    try:
        return PREVIEW_SCALES[preview_scale]
    except KeyError as exc:
        raise ImageDecodeError(f"Unsupported preview scale: {preview_scale}") from exc


def _resize_preview(image: np.ndarray, preview_scale: str) -> np.ndarray:
    divisor = _scale_divisor(preview_scale)
    if divisor == 1:
        return np.ascontiguousarray(image)
    height, width = image.shape[:2]
    target = (max(1, width // divisor), max(1, height // divisor))
    return np.ascontiguousarray(cv2.resize(image, target, interpolation=cv2.INTER_AREA))


def _to_bgr(image: np.ndarray, encoding: str) -> np.ndarray:
    if encoding == "bgr8":
        return np.ascontiguousarray(image)
    if encoding == "rgb8":
        return cv2.cvtColor(image, cv2.COLOR_RGB2BGR)
    if encoding == "mono8":
        return cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    if encoding == "bgra8":
        return cv2.cvtColor(image, cv2.COLOR_BGRA2BGR)
    if encoding == "rgba8":
        return cv2.cvtColor(image, cv2.COLOR_RGBA2BGR)
    scaled = cv2.convertScaleAbs(image, alpha=255.0 / 65535.0)
    return cv2.cvtColor(scaled, cv2.COLOR_GRAY2BGR)


def _validate_encoding(encoding: str) -> None:
    if encoding not in SUPPORTED_ENCODINGS:
        raise ImageDecodeError(f"Image encoding is unsupported: {encoding or '<empty>'}")


def _decode_builtin_raw(message: object, preview_scale: str) -> np.ndarray:
    from cv_bridge import CvBridge

    encoding = str(getattr(message, "encoding", ""))
    _validate_encoding(encoding)
    try:
        image = CvBridge().imgmsg_to_cv2(message, desired_encoding="passthrough")
    except Exception as exc:
        raise ImageDecodeError(f"Unable to decode Image ({encoding}): {exc}") from exc
    return _resize_preview(_to_bgr(image, encoding), preview_scale)


def _decode_compressed_data(data: object, preview_scale: str) -> np.ndarray:
    try:
        buffer = np.frombuffer(bytes(data), dtype=np.uint8)
    except (TypeError, ValueError) as exc:
        raise ImageDecodeError(f"Compressed image data is not byte-compatible: {exc}") from exc
    divisor = _scale_divisor(preview_scale)
    is_jpeg = buffer.size >= 2 and int(buffer[0]) == 0xFF and int(buffer[1]) == 0xD8
    reduced_flags = {
        1: cv2.IMREAD_UNCHANGED,
        2: cv2.IMREAD_REDUCED_COLOR_2,
        4: cv2.IMREAD_REDUCED_COLOR_4,
    }
    image = cv2.imdecode(buffer, reduced_flags[divisor] if is_jpeg else cv2.IMREAD_UNCHANGED)
    if image is None:
        raise ImageDecodeError("Unable to decode compressed image data")
    if image.ndim == 2:
        image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    elif image.shape[2] == 4:
        image = cv2.cvtColor(image, cv2.COLOR_BGRA2BGR)
    if not is_jpeg:
        return _resize_preview(image, preview_scale)
    return np.ascontiguousarray(image)


def _adapter_value(message: object, field_path: str | None, label: str) -> object:
    if not field_path:
        raise ImageDecodeError(f"Custom raw image mapping has no {label}")
    try:
        return resolve_field(message, field_path)
    except AttributeError as exc:
        raise ImageDecodeError(f"Configured {label} does not exist: {field_path}") from exc


def _decode_custom_raw(
    message: object,
    adapter: ImageTypeAdapter,
    preview_scale: str,
) -> np.ndarray:
    if adapter.fixed_encoding:
        encoding = adapter.fixed_encoding
    else:
        encoding = str(_adapter_value(message, adapter.encoding_field, "encoding_field"))
    _validate_encoding(encoding)
    try:
        width = int(_adapter_value(message, adapter.width_field, "width_field"))
        height = int(_adapter_value(message, adapter.height_field, "height_field"))
    except (TypeError, ValueError) as exc:
        raise ImageDecodeError(f"Image dimensions must be integers: {exc}") from exc
    if width <= 0 or height <= 0:
        raise ImageDecodeError(f"Image dimensions must be positive, got {width}x{height}")

    dtype = np.uint16 if encoding in {"16UC1", "mono16"} else np.uint8
    channels = 4 if encoding in {"bgra8", "rgba8"} else 3 if encoding in {"bgr8", "rgb8"} else 1
    row_bytes = width * channels * np.dtype(dtype).itemsize
    if adapter.step_field:
        try:
            step = int(resolve_field(message, adapter.step_field))
        except (AttributeError, TypeError, ValueError) as exc:
            raise ImageDecodeError(f"Invalid configured step_field '{adapter.step_field}': {exc}") from exc
    else:
        step = row_bytes
    if step < row_bytes:
        raise ImageDecodeError(f"Image step {step} is smaller than required row size {row_bytes}")

    data = _adapter_value(message, adapter.data_field, "data_field")
    try:
        raw = np.frombuffer(bytes(data), dtype=np.uint8)
    except (TypeError, ValueError) as exc:
        raise ImageDecodeError(f"Raw image data is not byte-compatible: {exc}") from exc
    required = height * step
    if raw.size < required:
        raise ImageDecodeError(
            f"Raw image data is too short: {raw.size} bytes, expected at least {required}"
        )
    packed = np.ascontiguousarray(raw[:required].reshape(height, step)[:, :row_bytes])
    if dtype == np.uint16:
        bigendian = False
        if adapter.bigendian_field:
            try:
                bigendian = bool(resolve_field(message, adapter.bigendian_field))
            except AttributeError as exc:
                raise ImageDecodeError(
                    f"Configured bigendian_field does not exist: {adapter.bigendian_field}"
                ) from exc
        image = packed.view(">u2" if bigendian else "<u2").reshape(height, width)
        image = image.astype(np.uint16, copy=False)
    elif channels == 1:
        image = packed.reshape(height, width)
    else:
        image = packed.reshape(height, width, channels)
    return _resize_preview(_to_bgr(image, encoding), preview_scale)


def decode_message(
    message: object,
    adapter: ImageTypeAdapter,
    preview_scale: str = "full",
) -> np.ndarray:
    try:
        if adapter.payload_kind == "compressed":
            return _decode_compressed_data(
                resolve_field(message, adapter.data_field),
                preview_scale,
            )
        if adapter.payload_kind == "raw":
            if adapter.is_builtin:
                return _decode_builtin_raw(message, preview_scale)
            return _decode_custom_raw(message, adapter, preview_scale)
    except AttributeError as exc:
        raise ImageDecodeError(
            f"Configured data_field does not exist for {adapter.message_type}: {adapter.data_field}"
        ) from exc
    raise ImageDecodeError(f"Unsupported payload_kind: {adapter.payload_kind}")


def decode_image(
    record: ImageFrameRecord,
    payload: bytes,
    adapter: ImageTypeAdapter | None = None,
    preview_scale: str = "full",
) -> np.ndarray:
    selected_adapter = adapter or ImageTypeRegistry().get(record.message_type)
    if selected_adapter is None or selected_adapter.message_type != record.message_type:
        raise ImageDecodeError(f"Unsupported image message type: {record.message_type}")
    message = _deserialize(payload, record.message_type)
    try:
        return decode_message(message, selected_adapter, preview_scale)
    except ImageDecodeError as exc:
        raise ImageDecodeError(f"Unable to decode {record.message_type}: {exc}") from exc
