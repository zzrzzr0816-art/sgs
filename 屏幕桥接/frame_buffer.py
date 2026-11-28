"""Bounded frame queue; caller synchronizes threads.

Standard session:decimal IDs use a sequence high-water mark. Opaque IDs have
only bounded recent deduplication, independent of queue consumption/overflow;
an opaque ID can be reused after eviction. Neither policy stores a whole video.
"""
from collections import deque
from dataclasses import replace
from .video_source import DecodedFrame


class _FrameIdGuard:
    """Two-phase validation: failed frames never consume ID/sequence history."""
    def __init__(self, capacity):
        if type(capacity) is not int or capacity < 1:
            raise ValueError('invalid_recent_id_capacity')
        self.capacity = capacity
        self._recent_ids = set()
        self._recent_order = deque()
        self._sequence_high_water = -1

    def check(self, frame):
        if frame.frame_id in self._recent_ids:
            raise ValueError('duplicate_frame_id')
        prefix = frame.session_id + ':'
        suffix = frame.frame_id[len(prefix):] if frame.frame_id.startswith(prefix) else ''
        sequence = int(suffix) if suffix and suffix.isascii() and suffix.isdecimal() else None
        if sequence is not None and sequence <= self._sequence_high_water:
            raise ValueError('non_increasing_frame_sequence')
        return sequence

    def remember(self, frame, sequence):
        if len(self._recent_order) == self.capacity:
            self._recent_ids.remove(self._recent_order.popleft())
        self._recent_order.append(frame.frame_id)
        self._recent_ids.add(frame.frame_id)
        if sequence is not None:
            self._sequence_high_water = sequence


class FrameBuffer:
    def __init__(self, capacity=3, *, recent_id_capacity=256):
        if type(capacity) is not int or capacity < 1:
            raise ValueError('invalid_buffer_capacity')
        self.capacity = capacity
        self._queue = deque()
        self._identity = None
        self._last_time = -1
        self.dropped_total = 0
        self._id_guard = _FrameIdGuard(recent_id_capacity)

    def __len__(self):
        return len(self._queue)

    @staticmethod
    def _add_gap(packet, count):
        return DecodedFrame(replace(packet.frame,
            dropped_before=packet.frame.dropped_before + count), packet.pixels)

    def put(self, packet):
        frame = packet.frame
        identity = (frame.session_id, frame.source, frame.time_domain, frame.layout_version,
                    frame.width, frame.height, frame.window_id)
        if self._identity is not None and identity != self._identity:
            raise ValueError('buffer_stream_changed')
        if frame.time_ns <= self._last_time:
            raise ValueError('buffer_non_increasing_time')
        sequence = self._id_guard.check(frame)
        if len(self._queue) == self.capacity:
            removed = self._queue.popleft()
            lost = 1 + removed.frame.dropped_before
            self.dropped_total += 1
            if self._queue:
                self._queue[0] = self._add_gap(self._queue[0], lost)
            else:
                packet = self._add_gap(packet, lost)
        self._queue.append(packet)
        self._identity, self._last_time = identity, frame.time_ns
        self._id_guard.remember(frame, sequence)

    def get(self):
        """Oldest retained frame, with all preceding discarded frames counted."""
        if not self._queue:
            raise IndexError('frame_buffer_empty')
        return self._queue.popleft()
