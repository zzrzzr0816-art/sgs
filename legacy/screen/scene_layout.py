"""Explicit pixel geometry; no guessed layout/seat remapping."""
from dataclasses import dataclass
from types import MappingProxyType
from sgs_core.common.pipeline_contracts import _bbox


@dataclass(frozen=True, kw_only=True)
class SceneLayout:
    version: str
    width: int
    height: int
    regions: dict

    def __post_init__(self):
        if not self.version.strip() or type(self.width) is not int or type(self.height) is not int or min(self.width, self.height) < 1:
            raise ValueError('invalid_layout')
        regions = {}
        for name, box in self.regions.items():
            if not isinstance(name, str) or not name.strip():
                raise ValueError('invalid_region_name')
            box = _bbox(box)
            if any(type(x) is not int for x in box) or box[2] > self.width or box[3] > self.height:
                raise ValueError('region_outside_layout_or_noninteger')
            regions[name] = box
        if not regions:
            raise ValueError('empty_layout')
        object.__setattr__(self, 'regions', MappingProxyType(regions))

    def validate_frame(self, frame):
        if (frame.layout_version, frame.width, frame.height) != (self.version, self.width, self.height):
            raise ValueError('frame_layout_mismatch')


@dataclass(frozen=True, kw_only=True)
class CropTranslation:
    """Reversible coordinates on a crop; pixel values never resized/stretched.

    The canvas outside the pasted rectangle is synthetic fill, not evidence.
    Only boxes fully inside the real crop may be mapped back to source pixels.
    """
    version: str
    source_size: tuple[int, int]
    source_rect: tuple[int, int, int, int]
    canvas_size: tuple[int, int]
    canvas_origin: tuple[int, int]

    def __post_init__(self):
        if not isinstance(self.version, str) or not self.version.strip():
            raise ValueError('missing_transform_version')
        for field in ('source_size', 'source_rect', 'canvas_size', 'canvas_origin'):
            object.__setattr__(self, field, tuple(getattr(self, field)))
        if any(type(n) is not int for n in (*self.source_size, *self.source_rect,
                                          *self.canvas_size, *self.canvas_origin)):
            raise ValueError('transform_requires_integer_pixels')
        if len(self.source_size) != 2 or len(self.canvas_size) != 2 or len(self.canvas_origin) != 2:
            raise ValueError('invalid_transform_dimensions')
        if min(*self.source_size, *self.canvas_size) < 1 or min(self.canvas_origin) < 0:
            raise ValueError('invalid_transform_dimensions')
        x1, y1, x2, y2 = _bbox(self.source_rect)
        if x2 > self.source_size[0] or y2 > self.source_size[1]:
            raise ValueError('crop_outside_source')
        if self.canvas_origin[0] + x2-x1 > self.canvas_size[0] or self.canvas_origin[1]+y2-y1 > self.canvas_size[1]:
            raise ValueError('crop_outside_canvas')

    @property
    def canvas_rect(self):
        x1, y1, x2, y2 = self.source_rect
        x, y = self.canvas_origin
        return x, y, x+x2-x1, y+y2-y1

    @staticmethod
    def _inside(box, area):
        x1, y1, x2, y2 = _bbox(box)
        if not (area[0] <= x1 < x2 <= area[2] and area[1] <= y1 < y2 <= area[3]):
            raise ValueError('bbox_outside_real_crop')
        return x1, y1, x2, y2

    def source_to_canvas(self, box):
        box = self._inside(box, self.source_rect)
        dx = self.canvas_origin[0]-self.source_rect[0]
        dy = self.canvas_origin[1]-self.source_rect[1]
        return box[0]+dx, box[1]+dy, box[2]+dx, box[3]+dy

    def canvas_to_source(self, box):
        box = self._inside(box, self.canvas_rect)
        dx = self.source_rect[0]-self.canvas_origin[0]
        dy = self.source_rect[1]-self.canvas_origin[1]
        return box[0]+dx, box[1]+dy, box[2]+dx, box[3]+dy

    def apply(self, pixels, *, fill=160):
        import numpy as np
        if pixels.dtype != np.uint8 or pixels.shape != (self.source_size[1], self.source_size[0], 3):
            raise ValueError('transform_source_pixels_mismatch')
        if type(fill) is not int or not 0 <= fill <= 255:
            raise ValueError('invalid_canvas_fill')
        canvas = np.full((self.canvas_size[1], self.canvas_size[0], 3), fill, np.uint8)
        x1, y1, x2, y2 = self.source_rect
        u1, v1, u2, v2 = self.canvas_rect
        canvas[v1:v2, u1:u2] = pixels[y1:y2, x1:x2]
        return canvas
