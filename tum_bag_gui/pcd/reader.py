from dataclasses import dataclass
from pathlib import Path

import numpy as np


class PcdFormatError(ValueError):
    pass


@dataclass(frozen=True)
class PcdHeader:
    version: str
    fields: tuple[str, ...]
    sizes: tuple[int, ...]
    types: tuple[str, ...]
    counts: tuple[int, ...]
    width: int
    height: int
    points: int
    data: str
    data_offset: int


@dataclass(frozen=True)
class PcdCloud:
    positions: np.ndarray
    intensity: np.ndarray | None

    def __post_init__(self) -> None:
        if self.positions.ndim != 2 or self.positions.shape[1] != 3:
            raise ValueError("PCD positions must have shape (N, 3)")
        if self.intensity is not None and self.intensity.shape != (len(self.positions),):
            raise ValueError("PCD intensity must have shape (N,)")

    @property
    def nbytes(self) -> int:
        value = int(self.positions.nbytes)
        if self.intensity is not None:
            value += int(self.intensity.nbytes)
        return value

    def __len__(self) -> int:
        return len(self.positions)


def _parse_ints(values: list[str], label: str) -> tuple[int, ...]:
    try:
        parsed = tuple(int(value) for value in values)
    except ValueError as exc:
        raise PcdFormatError(f"PCD {label} contains a non-integer value") from exc
    if not parsed or any(value <= 0 for value in parsed):
        raise PcdFormatError(f"PCD {label} values must be positive")
    return parsed


def _parse_header_bytes(raw: bytes, source: Path) -> PcdHeader:
    values: dict[str, list[str]] = {}
    offset = 0
    for line_number, line in enumerate(raw.splitlines(keepends=True), start=1):
        offset += len(line)
        try:
            text = line.decode("ascii").strip()
        except UnicodeDecodeError as exc:
            raise PcdFormatError(
                f"PCD header is not ASCII in {source} at line {line_number}"
            ) from exc
        if not text or text.startswith("#"):
            continue
        parts = text.split()
        key = parts[0].upper()
        values[key] = parts[1:]
        if key == "DATA":
            break
    else:
        raise PcdFormatError(f"PCD DATA header is missing: {source}")

    required = ("FIELDS", "SIZE", "TYPE", "WIDTH", "HEIGHT", "POINTS", "DATA")
    missing = [key for key in required if key not in values]
    if missing:
        raise PcdFormatError(f"PCD header is missing {', '.join(missing)}: {source}")
    fields = tuple(values["FIELDS"])
    sizes = _parse_ints(values["SIZE"], "SIZE")
    types = tuple(value.upper() for value in values["TYPE"])
    counts = (
        _parse_ints(values["COUNT"], "COUNT")
        if "COUNT" in values
        else tuple(1 for _ in fields)
    )
    if not fields or len({*fields}) != len(fields):
        raise PcdFormatError("PCD FIELDS must be non-empty and unique")
    if not (len(fields) == len(sizes) == len(types) == len(counts)):
        raise PcdFormatError("PCD FIELDS, SIZE, TYPE, and COUNT lengths differ")
    if any(value not in {"F", "I", "U"} for value in types):
        raise PcdFormatError("PCD TYPE supports only F, I, and U")
    try:
        width = int(values["WIDTH"][0])
        height = int(values["HEIGHT"][0])
        points = int(values["POINTS"][0])
    except (IndexError, ValueError) as exc:
        raise PcdFormatError("PCD WIDTH, HEIGHT, and POINTS must be integers") from exc
    if width < 0 or height <= 0 or points < 0 or width * height != points:
        raise PcdFormatError("PCD WIDTH * HEIGHT must equal POINTS")
    data = values["DATA"][0].lower() if values["DATA"] else ""
    if data not in {"ascii", "binary", "binary_compressed"}:
        raise PcdFormatError(f"Unsupported PCD DATA encoding: {data or '<empty>'}")
    return PcdHeader(
        version=(values.get("VERSION") or ["0.7"])[0],
        fields=fields,
        sizes=sizes,
        types=types,
        counts=counts,
        width=width,
        height=height,
        points=points,
        data=data,
        data_offset=offset,
    )


def read_pcd_header(path: str | Path) -> PcdHeader:
    source = Path(path).expanduser()
    try:
        with source.open("rb") as stream:
            raw = bytearray()
            while True:
                line = stream.readline()
                if not line:
                    break
                raw.extend(line)
                if line.lstrip().upper().startswith(b"DATA "):
                    break
                if len(raw) > 1024 * 1024:
                    raise PcdFormatError(f"PCD header exceeds 1 MB: {source}")
    except OSError as exc:
        raise PcdFormatError(f"Unable to read PCD header {source}: {exc}") from exc
    return _parse_header_bytes(bytes(raw), source)


def _scalar_dtype(type_name: str, size: int) -> np.dtype:
    mapping = {
        ("F", 4): "<f4",
        ("F", 8): "<f8",
        ("I", 1): "<i1",
        ("I", 2): "<i2",
        ("I", 4): "<i4",
        ("I", 8): "<i8",
        ("U", 1): "<u1",
        ("U", 2): "<u2",
        ("U", 4): "<u4",
        ("U", 8): "<u8",
    }
    try:
        return np.dtype(mapping[(type_name, size)])
    except KeyError as exc:
        raise PcdFormatError(f"Unsupported PCD scalar type: {type_name}{size}") from exc


def _structured_dtype(header: PcdHeader) -> np.dtype:
    fields = []
    for name, size, type_name, count in zip(
        header.fields, header.sizes, header.types, header.counts
    ):
        scalar = _scalar_dtype(type_name, size)
        fields.append((name, scalar) if count == 1 else (name, scalar, (count,)))
    return np.dtype(fields, align=False)


def _extract_cloud(values: np.ndarray, header: PcdHeader) -> PcdCloud:
    for coordinate in ("x", "y", "z"):
        if coordinate not in header.fields:
            raise PcdFormatError(f"PCD field '{coordinate}' is required")
        index = header.fields.index(coordinate)
        if header.counts[index] != 1:
            raise PcdFormatError(f"PCD field '{coordinate}' must have COUNT 1")
    positions = np.column_stack((values["x"], values["y"], values["z"]))
    positions = np.ascontiguousarray(positions, dtype=np.float32)
    if not np.all(np.isfinite(positions)):
        raise PcdFormatError("PCD XYZ values must be finite")
    intensity = None
    if "intensity" in header.fields:
        index = header.fields.index("intensity")
        if header.counts[index] != 1:
            raise PcdFormatError("PCD field 'intensity' must have COUNT 1")
        intensity = np.ascontiguousarray(values["intensity"], dtype=np.float32)
        if not np.all(np.isfinite(intensity)):
            raise PcdFormatError("PCD intensity values must be finite")
    return PcdCloud(positions, intensity)


def read_pcd(path: str | Path, max_bytes: int | None = None) -> PcdCloud:
    source = Path(path).expanduser()
    header = read_pcd_header(source)
    if header.data == "binary_compressed":
        raise PcdFormatError("PCD binary_compressed is not supported in V1")
    dtype = _structured_dtype(header)
    try:
        file_size = source.stat().st_size
    except OSError as exc:
        raise PcdFormatError(f"Unable to read PCD {source}: {exc}") from exc
    payload_size = file_size - header.data_offset
    decoded_size = header.points * (
        12 + (4 if "intensity" in header.fields else 0)
    )
    if max_bytes is not None:
        if max_bytes <= 0:
            raise ValueError("max_bytes must be positive")
        required = max(payload_size, decoded_size)
        if required > max_bytes:
            raise PcdFormatError(
                f"PCD {source.name} requires approximately "
                f"{required / (1024 * 1024):.1f} MB, above the "
                f"{max_bytes / (1024 * 1024):.1f} MB PCD cache limit"
            )
    if header.data == "binary":
        expected = header.points * dtype.itemsize
        if payload_size != expected:
            raise PcdFormatError(
                f"PCD binary payload size is {payload_size} bytes; expected {expected}"
            )
        try:
            values = np.fromfile(
                source,
                dtype=dtype,
                count=header.points,
                offset=header.data_offset,
            )
        except OSError as exc:
            raise PcdFormatError(f"Unable to read PCD {source}: {exc}") from exc
        if len(values) != header.points:
            raise PcdFormatError(
                f"PCD binary payload contains {len(values)} points; "
                f"expected {header.points}"
            )
    else:
        try:
            with source.open("rb") as stream:
                stream.seek(header.data_offset)
                payload = stream.read()
            flat = np.fromstring(payload.decode("ascii"), sep=" ", dtype=np.float64)
        except UnicodeDecodeError as exc:
            raise PcdFormatError("PCD ASCII payload is not ASCII") from exc
        except OSError as exc:
            raise PcdFormatError(f"Unable to read PCD {source}: {exc}") from exc
        columns = sum(header.counts)
        expected = header.points * columns
        if flat.size != expected:
            raise PcdFormatError(
                f"PCD ASCII payload has {flat.size} values; expected {expected}"
            )
        rows = flat.reshape(header.points, columns)
        values = np.empty(header.points, dtype=dtype)
        column = 0
        for name, count in zip(header.fields, header.counts):
            values[name] = rows[:, column] if count == 1 else rows[:, column : column + count]
            column += count
    return _extract_cloud(values, header)
