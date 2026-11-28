"""Pixel changes only; window changes are rejected before baseline updates.

ID policy: standard session:decimal sequences cannot repeat or decrease;
opaque IDs are deduplicated only within recent_id_capacity accepted frames.
Create a new observer explicitly when switching streams/windows.
"""
import numpy as np
from sgs_core.common.pipeline_contracts import Observation
from .frame_buffer import _FrameIdGuard


class RegionObserver:
    def __init__(self, layout, *, pixel_delta=12, changed_fraction=0.01, recent_id_capacity=256):
        if type(pixel_delta) is not int or not 0 <= pixel_delta <= 255 or not 0 <= changed_fraction <= 1:
            raise ValueError('invalid_change_threshold')
        self.layout, self.pixel_delta, self.changed_fraction = layout, pixel_delta, changed_fraction
        self._previous = None
        self._id_guard = _FrameIdGuard(recent_id_capacity)

    def observe(self, packet):
        frame = packet.frame
        self.layout.validate_frame(frame)
        previous = self._previous
        if previous is not None:
            old = previous.frame
            if (old.session_id, old.source, old.time_domain, old.window_id) != (frame.session_id, frame.source, frame.time_domain, frame.window_id):
                raise ValueError('region_observer_stream_changed')
            if frame.time_ns <= old.time_ns:
                raise ValueError('region_observer_non_increasing_time')
        sequence = self._id_guard.check(frame)
        result = []
        for name, box in self.layout.regions.items():
            x1, y1, x2, y2 = box
            reset = previous is None or frame.dropped_before > 0
            fraction = None
            if not reset:
                diff = np.abs(packet.pixels[y1:y2, x1:x2].astype(np.int16)
                              - previous.pixels[y1:y2, x1:x2].astype(np.int16))
                fraction = float(np.mean(np.max(diff, axis=2) > self.pixel_delta))
            changed = reset or fraction > self.changed_fraction
            result.append(Observation(session_id=frame.session_id, frame_id=frame.frame_id,
                observation_id=f'{frame.frame_id}:change:{name}', region=name,
                object_type='REGION_CHANGE', bbox=box, status='CONFIRMED',
                method='PIXEL_DIFFERENCE', visible_fields={'requires_observation': changed,
                    'changed_fraction': fraction, 'comparison_reset': reset,
                    'previous_frame_id': previous.frame.frame_id if previous else None}))
        self._previous = packet
        self._id_guard.remember(frame, sequence)
        return tuple(result)
