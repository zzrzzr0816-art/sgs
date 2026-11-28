"""Generated local video and synthetic packets, never real recognition evidence."""
import io
from dataclasses import replace
import shutil
import subprocess

import cv2
import numpy as np
import pytest

from screen_bridge.pipeline_contracts import Frame
from screen_bridge.video_source import VideoSource, DecodedFrame, parse_pts_ns
from screen_bridge.frame_buffer import FrameBuffer
from screen_bridge.scene_layout import SceneLayout
from screen_bridge.region_observer import RegionObserver


@pytest.fixture
def generated_video(tmp_path):
    path = tmp_path / 'generated.avi'
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*'MJPG'), 10, (32, 24))
    assert writer.isOpened(), 'MJPG encoder required for this generated-video test'
    for index in range(4):
        writer.write(np.full((24, 32, 3), index * 40, np.uint8))
    writer.release()
    return path


def packet(index, value=0, **changes):
    frame = Frame(**(dict(session_id='s', frame_id=f'f{index}', source='TEST',
        layout_version='l', image_ref=f'synthetic:{index}', width=8, height=6,
        pts_ns=index * 100, dropped_before=0) | changes))
    return DecodedFrame(frame, np.full((6, 8, 3), value, np.uint8))


def test_generated_video_pts_refs_and_eof(generated_video):
    with VideoSource(generated_video, session_id='s', layout_version='l') as source:
        frames = list(source)
        assert [p.frame.pts_ns for p in frames] == [0, 100_000_000, 200_000_000, 300_000_000]
        assert [p.frame.frame_id for p in frames] == [f's:{n:08d}' for n in range(4)]
        assert all(p.frame.time_domain == 'VIDEO_PTS' and p.frame.capture_monotonic_ns is None for p in frames)
        assert all(source.sha256 in p.frame.image_ref for p in frames)
        assert frames[3].pixels.mean() > frames[0].pixels.mean()
        with pytest.raises(StopIteration):
            next(source)
    with VideoSource(generated_video, session_id='s', layout_version='l') as replay:
        assert next(replay).frame == frames[0].frame


def test_generated_variable_pts_are_not_fps_derived(generated_video, tmp_path):
    output = tmp_path / 'variable.mkv'
    subprocess.run([shutil.which('ffmpeg'), '-v', 'error', '-i', str(generated_video),
        '-vf', r'setpts=if(eq(N\,0)\,0\,if(eq(N\,1)\,1\,if(eq(N\,2)\,4\,9)))/(10*TB)',
        '-fps_mode', 'vfr', '-c:v', 'ffv1', str(output)], check=True, timeout=15,
        capture_output=True)
    with VideoSource(output, session_id='vfr', layout_version='l') as source:
        assert [p.frame.pts_ns for p in source] == [0, 100_000_000, 400_000_000, 900_000_000]


@pytest.mark.parametrize('text', ['N/A', '-1', 'NaN', 'Infinity', '0.0000000001', ''])
def test_reject_bad_pts(text):
    with pytest.raises(ValueError):
        parse_pts_ns(text)


@pytest.mark.parametrize('times', ['0\n0\n', '0.2\n0.1\n', '0\n', '0\nN/A\n', '0\nMISSING\n'])
def test_reject_duplicate_reversed_missing_and_invalid_pts(generated_video, times):
    with VideoSource(generated_video, session_id='s', layout_version='l') as source:
        source._timestamps.close()
        source._timestamps = io.StringIO(''.join('frame\n' if t == 'MISSING' else
            f'frame|pts_time={t}\n' for t in times.splitlines()))
        next(source)
        with pytest.raises(ValueError):
            next(source)
        with pytest.raises(RuntimeError, match='failed'):
            next(source)


def test_reject_paths_corruption_and_mutation(tmp_path, generated_video):
    with pytest.raises(FileNotFoundError):
        VideoSource(tmp_path / 'missing.mp4', session_id='s', layout_version='l')
    with pytest.raises(ValueError, match='network'):
        VideoSource('//server/share/video.mp4', session_id='s', layout_version='l')
    bad = tmp_path / 'bad.avi'
    bad.write_bytes(b'RIFF0000AVI corrupt')
    with pytest.raises(ValueError, match='probe'):
        VideoSource(bad, session_id='s', layout_version='l')
    playlist = tmp_path / 'playlist.m3u8'
    playlist.write_text('#EXTM3U\nhttps://invalid.test/video')
    with pytest.raises(ValueError, match='unsupported'):
        VideoSource(playlist, session_id='s', layout_version='l')
    with VideoSource(generated_video, session_id='s', layout_version='l') as source:
        with generated_video.open('ab') as out:
            out.write(b'changed')
        with pytest.raises(ValueError, match='changed'):
            next(source)


@pytest.mark.parametrize('capacity', [1, 2, 3])
def test_finite_buffer_carries_all_gaps(capacity):
    queue = FrameBuffer(capacity)
    for n in range(9):
        queue.put(packet(n))
        assert len(queue) <= capacity
    first = queue.get()
    assert first.frame.frame_id == f'f{9-capacity}'
    assert first.frame.dropped_before == queue.dropped_total == 9-capacity
    assert all(queue.get().frame.dropped_before == 0 for _ in range(capacity-1))
    with pytest.raises(IndexError):
        queue.get()


def test_buffer_preserves_upstream_gaps_and_rejects_stream_change():
    queue = FrameBuffer(1)
    queue.put(packet(0, dropped_before=4))
    queue.put(packet(1, dropped_before=2))
    assert queue.get().frame.dropped_before == 7
    with pytest.raises(ValueError):
        queue.put(packet(1))
    with pytest.raises(ValueError):
        queue.put(packet(2, session_id='other'))
    with pytest.raises(ValueError):
        FrameBuffer(0)


def test_pixels_owned_and_readonly():
    original = np.zeros((6, 8, 3), np.uint8)
    item = DecodedFrame(packet(0).frame, original)
    original[:] = 255
    assert item.pixels.max() == 0
    with pytest.raises(ValueError):
        item.pixels[:] = 255


def test_change_gate_and_gap_reset():
    layout = SceneLayout(version='l', width=8, height=6, regions={'left': (0, 0, 4, 6), 'right': (4, 0, 8, 6)})
    observer = RegionObserver(layout)
    first = observer.observe(packet(0))
    assert all(r.visible_fields['comparison_reset'] for r in first)
    assert not any(r.visible_fields['requires_observation'] for r in observer.observe(packet(1)))
    item = packet(2)
    pixels = item.pixels.copy()
    pixels[:, :4] = 255
    rows = observer.observe(DecodedFrame(item.frame, pixels))
    assert [r.visible_fields['requires_observation'] for r in rows] == [True, False]
    reset = observer.observe(packet(3, dropped_before=1))
    assert all(r.visible_fields['comparison_reset'] for r in reset)
    with pytest.raises(ValueError):
        observer.observe(packet(3))
    with pytest.raises(ValueError):
        observer.observe(packet(4, layout_version='other'))


def test_layout_rejects_bad_geometry():
    for box in [(0, 0, 9, 6), (4, 0, 3, 6), (0.5, 0, 4, 6)]:
        with pytest.raises(ValueError):
            SceneLayout(version='l', width=8, height=6, regions={'a': box})


@pytest.fixture(params=['buffer', 'observer'])
def guarded_consumer(request):
    if request.param == 'buffer':
        consumer = FrameBuffer(capacity=1, recent_id_capacity=3)
        return consumer, consumer.put
    layout = SceneLayout(version='l', width=8, height=6, regions={'board': (0, 0, 8, 6)})
    consumer = RegionObserver(layout, recent_id_capacity=3)
    return consumer, consumer.observe


def test_recent_id_rejection_preserves_history_and_time(guarded_consumer):
    consumer, accept = guarded_consumer
    accept(packet(0, frame_id='opaque-a'))
    if isinstance(consumer, FrameBuffer):
        assert consumer.get().frame.frame_id == 'opaque-a'
    accept(packet(1, frame_id='opaque-b'))
    # Rejected pixel change and far-future timestamp must not poison baseline.
    with pytest.raises(ValueError, match='duplicate_frame_id'):
        accept(packet(100, value=255, frame_id='opaque-a'))
    with pytest.raises(ValueError, match='duplicate_frame_id'):
        accept(packet(101, value=255, frame_id='opaque-b'))
    result = accept(packet(2, frame_id='opaque-c'))
    if isinstance(consumer, FrameBuffer):
        assert consumer.dropped_total == 1
        retained = consumer.get().frame
        assert retained.frame_id == 'opaque-c' and retained.dropped_before == 1
    else:
        assert not result[0].visible_fields['requires_observation']
        assert result[0].visible_fields['previous_frame_id'] == 'opaque-b'


def test_opaque_id_eviction_is_explicitly_bounded(guarded_consumer):
    consumer, accept = guarded_consumer
    for index in range(1000):
        accept(packet(index, frame_id=f'opaque-{index}'))
        assert len(consumer._id_guard._recent_ids) <= 3
        assert len(consumer._id_guard._recent_order) <= 3
    # This is deliberately permitted: arbitrary old IDs have no global guarantee.
    accept(packet(1000, frame_id='opaque-0'))
    assert len(consumer._id_guard._recent_ids) == 3


def test_standard_sequence_rejects_remote_history_and_numeric_alias(guarded_consumer):
    consumer, accept = guarded_consumer
    for index in range(10):
        accept(packet(index, frame_id=f's:{index:08d}'))
    for label in ('s:00000000', 's:0', 's:8'):
        with pytest.raises(ValueError, match='non_increasing_frame_sequence'):
            accept(packet(100, value=255, frame_id=label))
    result = accept(packet(10, frame_id='s:00000010'))
    if isinstance(consumer, FrameBuffer):
        assert consumer.dropped_total == 10
        assert consumer.get().frame.frame_id == 's:00000010'
    else:
        assert not result[0].visible_fields['requires_observation']
        assert result[0].visible_fields['previous_frame_id'] == 's:00000009'


def test_window_rejection_preserves_baseline_and_unused_id(guarded_consumer):
    consumer, accept = guarded_consumer
    def live(index, window, value=0):
        return packet(index, value=value, source='LIVE', pts_ns=None,
                      capture_monotonic_ns=index*100, window_id=window)
    accept(live(0, 'window-a'))
    with pytest.raises(ValueError, match='stream_changed'):
        accept(live(100, 'window-b', value=255))
    # Same rejected ID may be accepted at a valid time in the original window.
    valid = live(1, 'window-a')
    valid = DecodedFrame(replace(valid.frame, frame_id='f100'), valid.pixels)
    result = accept(valid)
    if isinstance(consumer, FrameBuffer):
        assert consumer.dropped_total == 1
        assert consumer.get().frame.window_id == 'window-a'
    else:
        assert not result[0].visible_fields['requires_observation']
        assert result[0].visible_fields['previous_frame_id'] == 'f0'


def test_time_and_layout_rejection_do_not_claim_sequence(guarded_consumer):
    consumer, accept = guarded_consumer
    accept(packet(0, frame_id='s:0'))
    with pytest.raises(ValueError, match='non_increasing_time'):
        accept(packet(0, value=255, frame_id='s:100'))
    with pytest.raises(ValueError):
        accept(packet(100, value=255, frame_id='s:100', layout_version='other'))
    result = accept(packet(1, frame_id='s:1'))
    if isinstance(consumer, FrameBuffer):
        assert consumer.dropped_total == 1
        assert consumer.get().frame.frame_id == 's:1'
    else:
        assert not result[0].visible_fields['requires_observation']
        assert result[0].visible_fields['previous_frame_id'] == 's:0'


@pytest.mark.parametrize('capacity', [0, -1, True, 1.5])
def test_invalid_recent_id_capacity(capacity):
    with pytest.raises(ValueError, match='recent_id_capacity'):
        FrameBuffer(recent_id_capacity=capacity)
    layout = SceneLayout(version='l', width=8, height=6, regions={'board': (0, 0, 8, 6)})
    with pytest.raises(ValueError, match='recent_id_capacity'):
        RegionObserver(layout, recent_id_capacity=capacity)
