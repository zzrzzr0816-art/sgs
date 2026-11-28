"""Sequential local video decoding with original presentation timestamps.

ffprobe indexes timestamps on temporary disk, never retaining all pixels/PTS in
memory. No FPS-derived timestamps, frame seeking, screen capture or network input.
Image references resolve to the hashed video plus zero-based decoded frame index.
"""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile

import cv2
import numpy as np

from sgs_core.common.pipeline_contracts import Frame


def file_sha256(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def parse_pts_ns(text):
    try:
        value = Decimal(text.strip()) * 1_000_000_000
        if not value.is_finite() or value < 0 or value != value.to_integral_value():
            raise ValueError('invalid_pts')
        return int(value)
    except (InvalidOperation, AttributeError):
        raise ValueError('invalid_pts') from None


@dataclass(frozen=True, slots=True)
class DecodedFrame:
    frame: Frame
    pixels: np.ndarray

    def __post_init__(self):
        image = self.pixels
        if (not isinstance(image, np.ndarray) or image.dtype != np.uint8
                or image.shape != (self.frame.height, self.frame.width, 3)):
            raise ValueError('expected_uint8_bgr_frame')
        image = image.copy()
        image.flags.writeable = False
        object.__setattr__(self, 'pixels', image)


class VideoSource:
    """Context-managed iterator; decode errors are fatal, clean EOF is repeatable.

    ffprobe must be locally installed. Probe timeout bounds indexing, not decoder
    performance; this offline source does not claim a live ten-second guarantee.
    """
    def __init__(self, path, *, session_id, layout_version, probe_timeout=30):
        if str(path).startswith(('\\\\', '//')):
            raise ValueError('network_video_path_forbidden')
        self.path = Path(path).resolve(strict=True)
        if not self.path.is_file():
            raise ValueError('video_path_not_file')
        with self.path.open('rb') as stream:
            header = stream.read(16)
        if not (header.startswith(b'\x1aE\xdf\xa3') or header[4:8] == b'ftyp'
                or (header[:4] == b'RIFF' and header[8:12] == b'AVI ')):
            raise ValueError('unsupported_local_video_container')
        if not session_id.strip() or not layout_version.strip():
            raise ValueError('missing_session_or_layout')
        probe = shutil.which('ffprobe')
        if probe is None:
            raise RuntimeError('ffprobe_unavailable')
        self.session_id, self.layout_version = session_id, layout_version
        self._signature = self._file_signature()
        self.sha256 = file_sha256(self.path)
        self._temp = tempfile.TemporaryDirectory(prefix='sgs-video-pts-')
        self._capture = self._timestamps = None
        self._index, self._last_pts = 0, -1
        self._closed = self._eof = self._failed = False
        try:
            index = Path(self._temp.name) / 'pts.txt'
            errors = Path(self._temp.name) / 'probe-errors.txt'
            with index.open('wb') as output, errors.open('wb') as err:
                result = subprocess.run([probe, '-v', 'error', '-protocol_whitelist', 'file,pipe', '-select_streams', 'v:0',
                    '-show_entries', 'frame=pts_time', '-of', 'compact=p=1:nk=0',
                    str(self.path)], stdout=output, stderr=err, timeout=probe_timeout,
                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            if result.returncode or errors.stat().st_size:
                raise ValueError('video_probe_failed')
            self._timestamps = index.open(encoding='utf-8')
            self._capture = cv2.VideoCapture(str(self.path))
            if not self._capture.isOpened():
                raise ValueError('video_decode_open_failed')
        except BaseException:
            self.close()
            raise

    def __iter__(self):
        return self

    def _file_signature(self):
        stat = self.path.stat()
        return stat.st_size, stat.st_mtime_ns

    def _next_pts(self):
        # Explicit frame records distinguish missing timestamps from side data.
        for line in self._timestamps:
            if line.startswith('frame|') or line.strip() == 'frame':
                fields = [field.split('=', 1)[1] for field in line.strip().split('|')
                          if field.startswith('pts_time=')]
                if len(fields) != 1:
                    raise ValueError('missing_video_pts')
                return parse_pts_ns(fields[0])
            if line.strip():
                raise ValueError('unexpected_probe_record')
        return None

    def __next__(self):
        if self._failed:
            raise RuntimeError('video_source_failed')
        if self._closed or self._eof:
            raise StopIteration
        try:
            if self._file_signature() != self._signature:
                raise ValueError('video_file_changed')
            pts = self._next_pts()
            ok, pixels = self._capture.read()
            if pts is None and not ok:
                if not self._index:
                    raise ValueError('video_has_no_frames')
                self._eof = True
                raise StopIteration
            if pts is None or not ok:
                raise ValueError('video_decode_timestamp_mismatch')
            if pts <= self._last_pts:
                raise ValueError('non_increasing_video_pts')
            height, width = pixels.shape[:2]
            frame = Frame(session_id=self.session_id, frame_id=f'{self.session_id}:{self._index:08d}',
                source='VIDEO', layout_version=self.layout_version, pts_ns=pts,
                image_ref=f'{self.path.as_uri()}#sha256={self.sha256}&frame={self._index}&pts_ns={pts}',
                width=width, height=height)
            packet = DecodedFrame(frame, pixels)
            self._index += 1
            self._last_pts = pts
            return packet
        except StopIteration:
            raise
        except Exception:
            self._failed = True
            self.close()
            raise

    def close(self):
        if self._capture is not None:
            self._capture.release()
        if self._timestamps is not None:
            self._timestamps.close()
        self._temp.cleanup()
        self._closed = True

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
