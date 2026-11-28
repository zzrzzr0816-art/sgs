"""Frame-bound pixel targets; never maps coordinates to an OS device."""
from dataclasses import dataclass
import math
from sgs_core.common.pipeline_contracts import Frame, Observation, validate_observation_frame


@dataclass(frozen=True, kw_only=True)
class TouchPoint:
    session_id: str
    window_id: str
    layout_version: str
    frame_id: str
    object_id: str
    bbox: tuple
    x: float
    y: float
    status: str = 'CONFIRMED'
    occluded: bool = False

    def __post_init__(self):
        object.__setattr__(self, 'bbox', tuple(self.bbox))

    @classmethod
    def from_observation(cls, frame: Frame, observation: Observation, *, object_id):
        validate_observation_frame(observation, frame)
        x1, y1, x2, y2 = observation.bbox
        return cls(session_id=frame.session_id, window_id=frame.window_id,
                   layout_version=frame.layout_version, frame_id=frame.frame_id,
                   object_id=object_id, bbox=observation.bbox, x=(x1+x2)/2,
                   y=(y1+y2)/2, status=observation.status, occluded=observation.occluded)

    def validate(self, frame, *, object_id):
        if (self.session_id, self.window_id, self.layout_version, self.frame_id,
                self.object_id) != (frame.session_id, frame.window_id,
                                    frame.layout_version, frame.frame_id, object_id):
            raise ValueError('TOUCH_BINDING_CHANGED')
        if self.status != 'CONFIRMED' or self.occluded:
            raise ValueError('TOUCH_UNCERTAIN')
        if not self.object_id or len(self.bbox) != 4:
            raise ValueError('INVALID_TOUCH')
        x1, y1, x2, y2 = self.bbox
        if (not all(type(v) in (int, float) and math.isfinite(v)
                    for v in (*self.bbox, self.x, self.y))
                or not 0 <= x1 <= self.x < x2 <= frame.width
                or not 0 <= y1 <= self.y < y2 <= frame.height):
            raise ValueError('TOUCH_OUTSIDE_FRAME')
