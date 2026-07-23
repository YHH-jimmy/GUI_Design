import csv
import io
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping


STANDARD_RAW_TYPE = "sensor_msgs/msg/Image"
STANDARD_COMPRESSED_TYPE = "sensor_msgs/msg/CompressedImage"


@dataclass(frozen=True)
class ImageTypeAdapter:
    message_type: str
    payload_kind: str
    data_field: str
    encoding_field: str | None = None
    width_field: str | None = None
    height_field: str | None = None
    step_field: str | None = None
    bigendian_field: str | None = None
    timestamp_field: str | None = None
    timestamp_unit: str | None = None
    fixed_encoding: str | None = None
    is_builtin: bool = False


BUILTIN_ADAPTERS = (
    ImageTypeAdapter(
        message_type=STANDARD_RAW_TYPE,
        payload_kind="raw",
        data_field="data",
        encoding_field="encoding",
        width_field="width",
        height_field="height",
        step_field="step",
        bigendian_field="is_bigendian",
        timestamp_field="header.stamp",
        is_builtin=True,
    ),
    ImageTypeAdapter(
        message_type=STANDARD_COMPRESSED_TYPE,
        payload_kind="compressed",
        data_field="data",
        timestamp_field="header.stamp",
        is_builtin=True,
    ),
)

TSV_COLUMNS = (
    "message_type",
    "payload_kind",
    "data_field",
    "encoding_field",
    "width_field",
    "height_field",
    "step_field",
    "bigendian_field",
    "timestamp_field",
    "timestamp_unit",
    "fixed_encoding",
)


class ImageTypeRegistry:
    def __init__(self, custom_adapters: list[ImageTypeAdapter] | tuple[ImageTypeAdapter, ...] = ()):
        self._adapters = {adapter.message_type: adapter for adapter in BUILTIN_ADAPTERS}
        for adapter in custom_adapters:
            if adapter.message_type in self._adapters:
                raise ValueError(
                    f"Custom image type cannot replace built-in type: {adapter.message_type}"
                )
            self._adapters[adapter.message_type] = adapter

    def get(self, message_type: str) -> ImageTypeAdapter | None:
        return self._adapters.get(message_type)

    def require(self, message_type: str) -> ImageTypeAdapter:
        adapter = self.get(message_type)
        if adapter is None:
            raise ValueError(f"Unsupported image topic type: {message_type}")
        return adapter

    @property
    def supported_types(self) -> frozenset[str]:
        return frozenset(self._adapters)

    @property
    def custom_types(self) -> tuple[str, ...]:
        return tuple(
            message_type
            for message_type, adapter in self._adapters.items()
            if not adapter.is_builtin
        )

    @classmethod
    def from_tsv(cls, path: str | Path) -> "ImageTypeRegistry":
        return cls(load_custom_image_types(path))


def resolve_field(value: object, field_path: str) -> Any:
    if not field_path:
        raise ValueError("Field path must not be empty")
    current: Any = value
    for part in field_path.split("."):
        if isinstance(current, Mapping):
            if part not in current:
                raise AttributeError(f"Field path does not exist: {field_path}")
            current = current[part]
        else:
            try:
                current = getattr(current, part)
            except AttributeError as exc:
                raise AttributeError(f"Field path does not exist: {field_path}") from exc
    return current


def _optional(row: dict[str, str | None], key: str) -> str | None:
    value = (row.get(key) or "").strip()
    return value or None


def _validate_adapter(adapter: ImageTypeAdapter, line_number: int) -> None:
    prefix = f"Custom image type TSV line {line_number}"
    if not adapter.message_type:
        raise ValueError(f"{prefix}: message_type is required")
    if adapter.payload_kind not in {"raw", "compressed"}:
        raise ValueError(f"{prefix}: payload_kind must be raw or compressed")
    if adapter.timestamp_unit not in {None, "sec", "ms", "us", "ns"}:
        raise ValueError(f"{prefix}: timestamp_unit must be sec, ms, us, ns, or empty")
    if adapter.timestamp_unit and not adapter.timestamp_field:
        raise ValueError(f"{prefix}: timestamp_unit requires timestamp_field")
    if not adapter.data_field:
        raise ValueError(f"{prefix}: data_field is required")
    if adapter.payload_kind == "raw":
        missing = [
            name
            for name, value in (
                ("width_field", adapter.width_field),
                ("height_field", adapter.height_field),
            )
            if not value
        ]
        if missing:
            raise ValueError(f"{prefix}: raw mapping requires {', '.join(missing)}")
        if not adapter.encoding_field and not adapter.fixed_encoding:
            raise ValueError(
                f"{prefix}: raw mapping requires encoding_field or fixed_encoding"
            )


def load_custom_image_types(path: str | Path) -> list[ImageTypeAdapter]:
    tsv_path = Path(path).expanduser()
    if not tsv_path.is_file():
        raise FileNotFoundError(f"Custom image type TSV does not exist: {tsv_path}")
    try:
        lines = [
            line
            for line in tsv_path.read_text(encoding="utf-8-sig").splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        ]
    except OSError as exc:
        raise OSError(f"Unable to read custom image type TSV {tsv_path}: {exc}") from exc
    if not lines:
        raise ValueError(f"Custom image type TSV is empty: {tsv_path}")

    reader = csv.DictReader(io.StringIO("\n".join(lines)), delimiter="\t")
    if reader.fieldnames is None:
        raise ValueError(f"Custom image type TSV has no header: {tsv_path}")
    fieldnames = [name.strip() for name in reader.fieldnames]
    required = {"message_type", "payload_kind", "data_field"}
    missing_columns = sorted(required - set(fieldnames))
    unknown_columns = sorted(set(fieldnames) - set(TSV_COLUMNS))
    if missing_columns:
        raise ValueError(
            f"Custom image type TSV is missing columns: {', '.join(missing_columns)}"
        )
    if unknown_columns:
        raise ValueError(
            f"Custom image type TSV has unknown columns: {', '.join(unknown_columns)}"
        )

    adapters: list[ImageTypeAdapter] = []
    seen: set[str] = set()
    for row_number, row in enumerate(reader, start=2):
        adapter = ImageTypeAdapter(
            message_type=(row.get("message_type") or "").strip(),
            payload_kind=(row.get("payload_kind") or "").strip().lower(),
            data_field=(row.get("data_field") or "").strip(),
            encoding_field=_optional(row, "encoding_field"),
            width_field=_optional(row, "width_field"),
            height_field=_optional(row, "height_field"),
            step_field=_optional(row, "step_field"),
            bigendian_field=_optional(row, "bigendian_field"),
            timestamp_field=_optional(row, "timestamp_field"),
            timestamp_unit=_optional(row, "timestamp_unit"),
            fixed_encoding=_optional(row, "fixed_encoding"),
        )
        _validate_adapter(adapter, row_number)
        if adapter.message_type in seen:
            raise ValueError(
                f"Custom image type TSV line {row_number}: duplicate message_type "
                f"{adapter.message_type}"
            )
        seen.add(adapter.message_type)
        adapters.append(adapter)
    return adapters


def default_custom_types_path() -> Path | None:
    try:
        from ament_index_python.packages import get_package_share_directory

        installed = Path(get_package_share_directory("tum_bag_gui")) / "config" / "custom_image_types.tsv"
        if installed.is_file():
            return installed
    except (ImportError, LookupError):
        pass
    source = Path(__file__).resolve().parents[2] / "config" / "custom_image_types.tsv"
    return source if source.is_file() else None
