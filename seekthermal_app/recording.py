"""Snapshots, raw frame export, and a tiny MJPEG AVI writer.

The camera is only 207x154, so frames are stored at 4x display resolution for
the colour PNG/AVI and at native resolution for the raw 16-bit PNG.
"""

from __future__ import annotations

import io
import json
import os
import struct
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from .processing import rotate_array


def _windows_known_folder(name: str) -> Path | None:
    if os.name != "nt":
        return None
    try:
        import winreg
    except ImportError:
        return None
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
        ) as key:
            value, _kind = winreg.QueryValueEx(key, name)
        return Path(os.path.expandvars(str(value)))
    except OSError:
        return None


def _fallback_base() -> Path:
    home = Path.home()
    for candidate in (home / "Pictures", home / "Videos", home / "Documents"):
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            return candidate
        except OSError:
            continue
    return Path.cwd()


def default_capture_directory(kind: str = "snapshots") -> Path:
    """Return (and create) a user-friendly output folder."""

    if kind == "videos":
        known = _windows_known_folder("My Video")
        base = known if known and known.parent.exists() else _fallback_base() / "Videos"
        folder = Path(base) / "Seek Thermal"
    else:
        known = _windows_known_folder("My Pictures")
        base = known if known and known.parent.exists() else _fallback_base() / "Pictures"
        folder = Path(base) / "Seek Thermal"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        return folder
    except OSError:
        fallback = Path.cwd() / "captures" / kind
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback


@dataclass(frozen=True)
class CapturePaths:
    color: Path
    raw: Path
    metadata: Path


def _timestamp_slug() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S-%f")[:-3]


def save_capture(
    *,
    color_image: Image.Image,
    raw_image: np.ndarray,
    rotation: int,
    metadata: dict[str, Any] | None = None,
    directory: Path | None = None,
) -> CapturePaths:
    """Save a colour PNG, a 16-bit signal-level PNG, and JSON metadata."""

    target = Path(directory) if directory is not None else default_capture_directory("snapshots")
    target.mkdir(parents=True, exist_ok=True)
    slug = _timestamp_slug()
    color_path = target / f"seek-{slug}.png"
    raw_path = target / f"seek-{slug}-raw16.png"
    meta_path = target / f"seek-{slug}.json"

    color_image.save(color_path, format="PNG", optimize=True)

    rotated = rotate_array(np.asarray(raw_image), rotation)
    raw_u16 = np.clip(np.rint(rotated), 0, 65535).astype(np.uint16)
    Image.fromarray(raw_u16).save(raw_path, format="PNG", optimize=True)

    payload: dict[str, Any] = {
        "captured_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "application": "Seek Thermal Viewer",
        "camera": "Seek Thermal Compact / CompactXR (289d:0010)",
        "resolution": {"width": 207, "height": 154},
        "color_image": color_path.name,
        "raw_image": raw_path.name,
        "raw_image_encoding": "16-bit unsigned signal levels, display orientation",
        "rotation_clockwise_degrees": int(rotation) % 360,
        "note": (
            "Raw values are relative radiometric signal levels from the "
            "FFC-corrected sensor data, not calibrated Celsius readings."
        ),
    }
    if metadata:
        payload.update(metadata)
    meta_path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return CapturePaths(color=color_path, raw=raw_path, metadata=meta_path)


class MJPEGWriter:
    """Streaming Motion-JPEG AVI writer.

    Only the subset of AVI needed for one MJPEG video stream is written.  The
    file can be played by Windows Media Player, VLC, browsers, and ffmpeg.
    """

    def __init__(
        self,
        path: Path,
        *,
        width: int,
        height: int,
        fps: float = 9.0,
        quality: int = 88,
    ) -> None:
        if width <= 0 or height <= 0:
            raise ValueError("AVI dimensions must be positive")
        if not 1.0 <= fps <= 240.0:
            raise ValueError("FPS must be between 1 and 240")
        self.path = Path(path)
        self.width = int(width)
        self.height = int(height)
        self.fps = float(fps)
        self.quality = int(quality)
        self._file = None
        self._frames = 0
        self._index: list[tuple[int, int]] = []
        self._max_frame_size = 0
        self._movi_fourcc_pos = 0
        self._started_at = 0.0
        self._closed = False
        self._last_error: Exception | None = None

    @property
    def frame_count(self) -> int:
        return self._frames

    @property
    def duration(self) -> float:
        if self._started_at and self._frames:
            return time.monotonic() - self._started_at
        return 0.0

    def open(self) -> "MJPEGWriter":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._file = open(self.path, "w+b")
        self._started_at = time.monotonic()
        self._write_headers()
        return self

    def __enter__(self) -> "MJPEGWriter":
        return self.open()

    def __exit__(self, *exc_info) -> None:
        self.close()

    def _write_headers(self) -> None:
        assert self._file is not None
        fps_rate = max(1, int(round(self.fps * 1000)))
        fps_scale = 1000
        microsec_per_frame = max(1, int(round(1_000_000 / self.fps)))
        max_bytes = max(1, int(self.width * self.height * 3 * self.fps))

        # ---- RIFF / LIST hdrl / avih ----
        self._file.write(b"RIFF")
        riff_size_pos = self._file.tell()
        self._file.write(struct.pack("<I", 0))
        self._file.write(b"AVI ")

        self._file.write(b"LIST")
        hdrl_size_pos = self._file.tell()
        self._file.write(struct.pack("<I", 0))
        hdrl_start = self._file.tell()
        self._file.write(b"hdrl")

        self._file.write(b"avih")
        self._file.write(struct.pack("<I", 56))
        avih_start = self._file.tell()
        self._file.write(
            struct.pack(
                "<IIIIIIIIII4I",
                microsec_per_frame,
                max_bytes,
                0,  # dwPaddingGranularity
                0x10,  # AVIF_HASINDEX
                0,  # dwTotalFrames (patched on close)
                0,  # dwInitialFrames
                1,  # dwStreams
                max_bytes // max(1, int(self.fps)),  # dwSuggestedBufferSize
                self.width,
                self.height,
                0,
                0,
                0,
                0,
            )
        )

        # ---- LIST strl / strh / strf ----
        self._file.write(b"LIST")
        strl_size_pos = self._file.tell()
        self._file.write(struct.pack("<I", 0))
        strl_start = self._file.tell()
        self._file.write(b"strl")

        self._file.write(b"strh")
        self._file.write(struct.pack("<I", 56))
        strh_start = self._file.tell()
        self._file.write(
            struct.pack(
                "<4s4sIHHIIIIIIIIhhhh",
                b"vids",
                b"MJPG",
                0,  # dwFlags
                0,  # wPriority
                0,  # wLanguage
                0,  # dwInitialFrames
                fps_scale,
                fps_rate,
                0,  # dwStart
                0,  # dwLength (patched on close)
                max_bytes // max(1, int(self.fps)),
                0xFFFFFFFF,  # dwQuality
                0,  # dwSampleSize
                0,
                0,
                self.width,
                self.height,
            )
        )

        self._file.write(b"strf")
        self._file.write(struct.pack("<I", 40))
        self._file.write(
            struct.pack(
                "<IiiHH4sIiiII",
                40,
                self.width,
                self.height,
                1,
                24,
                b"MJPG",
                self.width * self.height * 3,
                0,
                0,
                0,
                0,
            )
        )

        strl_end = self._file.tell()
        self._patch_size(strl_size_pos, strl_end - strl_start)

        hdrl_end = self._file.tell()
        self._patch_size(hdrl_size_pos, hdrl_end - hdrl_start)

        # ---- LIST movi ----
        self._file.write(b"LIST")
        movi_size_pos = self._file.tell()
        self._file.write(struct.pack("<I", 0))
        self._movi_fourcc_pos = self._file.tell()
        self._file.write(b"movi")

        self._offsets = {
            "riff_size": riff_size_pos,
            "movi_size": movi_size_pos,
            "avih_start": avih_start,
            "strh_start": strh_start,
        }

    def _patch_size(self, position: int, size: int) -> None:
        assert self._file is not None
        current = self._file.tell()
        self._file.seek(position)
        self._file.write(struct.pack("<I", size))
        self._file.seek(current)

    def add_frame(self, image: Image.Image) -> None:
        """Encode and append one RGB frame."""

        if self._closed or self._file is None:
            raise RuntimeError("The AVI writer is not open")
        if image.mode != "RGB":
            image = image.convert("RGB")
        if image.size != (self.width, self.height):
            image = image.resize((self.width, self.height), Image.Resampling.BICUBIC)

        buffer = io.BytesIO()
        image.save(buffer, format="JPEG", quality=self.quality, optimize=False)
        payload = buffer.getvalue()

        chunk_offset = self._file.tell() - self._movi_fourcc_pos
        self._file.write(b"00dc")
        self._file.write(struct.pack("<I", len(payload)))
        self._file.write(payload)
        if len(payload) & 1:
            self._file.write(b"\x00")
        self._index.append((chunk_offset, len(payload)))
        self._frames += 1
        self._max_frame_size = max(self._max_frame_size, len(payload))

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        file = self._file
        if file is None:
            return
        try:
            # ---- idx1 ----
            index_start = file.tell()
            file.write(b"idx1")
            file.write(struct.pack("<I", 16 * len(self._index)))
            for offset, length in self._index:
                file.write(b"00dc")
                file.write(struct.pack("<III", 0x10, offset, length))
            file_end = file.tell()

            movi_size = index_start - self._movi_fourcc_pos
            self._patch_size(self._offsets["movi_size"], movi_size)
            self._patch_size(self._offsets["riff_size"], file_end - 8)

            # avih.dwTotalFrames, strh.dwLength
            file.seek(self._offsets["avih_start"] + 16)
            file.write(struct.pack("<I", self._frames))
            file.seek(self._offsets["avih_start"] + 28)
            file.write(struct.pack("<I", self._max_frame_size or (self.width * self.height)))
            file.seek(self._offsets["strh_start"] + 32)
            file.write(struct.pack("<I", self._frames))
            file.seek(self._offsets["strh_start"] + 36)
            file.write(
                struct.pack(
                    "<I",
                    self._max_frame_size or (self.width * self.height),
                )
            )
        finally:
            try:
                file.flush()
            except Exception:
                pass
            file.close()
            self._file = None

    def abort(self) -> None:
        """Close and remove a partial recording."""
        self.close()
        try:
            self.path.unlink(missing_ok=True)
        except OSError:
            pass


def record_path(directory: Path | None = None) -> Path:
    folder = Path(directory) if directory is not None else default_capture_directory("videos")
    return folder / f"seek-{_timestamp_slug()}.avi"


def open_in_explorer(path: Path) -> bool:
    """Reveal a file or folder in Windows Explorer (best effort)."""

    target = Path(path)
    try:
        if target.is_file():
            if os.name == "nt":
                os.startfile(str(target.parent))  # type: ignore[attr-defined]
            else:
                return False
        else:
            if os.name == "nt":
                os.startfile(str(target))  # type: ignore[attr-defined]
            else:
                return False
        return True
    except Exception:
        return False


if sys.version_info < (3, 9):  # pragma: no cover - packaged app targets 3.12
    raise RuntimeError("Seek Thermal Viewer requires Python 3.9 or newer")
