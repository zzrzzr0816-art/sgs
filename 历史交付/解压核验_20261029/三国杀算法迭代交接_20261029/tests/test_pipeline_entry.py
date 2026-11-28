"""Generated footage verifies plumbing only, never actual game recognition."""
import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from screen_bridge.pipeline import inspect_video, replay_observations
from screen_bridge.pipeline_viewer import write_session_view


@pytest.fixture
def footage(tmp_path):
    video = tmp_path / "synthetic.avi"
    writer = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*"MJPG"), 5, (32, 24))
    assert writer.isOpened()
    for level in (0, 128, 128):
        writer.write(np.full((24, 32, 3), level, np.uint8))
    writer.release()
    layout = tmp_path / "layout.json"
    layout.write_text(json.dumps(dict(version="generated/1", width=32, height=24,
        regions={"board": [0, 0, 32, 24]})), encoding="utf-8")
    return video, layout


def test_generated_video_to_observation_stream(footage, tmp_path):
    video, layout = footage
    output = tmp_path / "session"
    summary = inspect_video(video, layout, output, session_id="test", max_frames=5)
    assert summary["frames"] == summary["observation_count"] == 3
    assert summary["complete_video"] and summary["game_events_inferred"] == 0
    assert summary["real_recognition_accuracy"] is None
    rows = [json.loads(line) for line in (output / "frames.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [r["frame"]["pts_ns"] for r in rows] == [0, 200_000_000, 400_000_000]
    assert [r["observations"][0]["visible_fields"]["requires_observation"] for r in rows] == [True, True, False]
    with pytest.raises(FileExistsError):
        inspect_video(video, layout, output, session_id="test")


def test_frame_limit_and_failure_do_not_claim_complete(footage, tmp_path):
    video, layout = footage
    assert inspect_video(video, layout, tmp_path / "limited", session_id="s", max_frames=1)["stop_reason"] == "FRAME_LIMIT"
    bad = json.loads(layout.read_text(encoding="utf-8"))
    bad["width"] = 33
    layout.write_text(json.dumps(bad), encoding="utf-8")
    output = tmp_path / "failed"
    with pytest.raises(ValueError):
        inspect_video(video, layout, output, session_id="s")
    summary = json.loads((output / "summary.json").read_text(encoding="utf-8"))
    assert summary["status"] == "FAILED" and summary["frames"] == 0
    assert not summary["complete_video"]


def test_selected_pts_range_does_not_claim_full_video(footage, tmp_path):
    video, layout = footage
    output = tmp_path / "range"
    summary = inspect_video(video, layout, output, session_id="s", start_pts_ns=200_000_000)
    assert summary["frames"] == 2 and summary["skipped_prefix_frames"] == 1
    assert summary["first_processed_pts_ns"] == 200_000_000
    assert summary["last_processed_pts_ns"] == 400_000_000
    assert summary["complete_requested_range"] and not summary["complete_video"]
    with pytest.raises(ValueError, match="no_frames"):
        inspect_video(video, layout, tmp_path / "beyond", session_id="s", start_pts_ns=999_000_000)


def test_structured_fixture_to_immutable_journal_and_viewer(tmp_path):
    fixture = Path(__file__).resolve().parents[1] / "模拟日志/协作开发/state/synthetic_input.json"
    output = tmp_path / "replay"
    result = replay_observations(fixture, output, provenance="SYNTHETIC_FRAME")
    records = [json.loads(line) for line in (output / "records.jsonl").read_text(encoding="utf-8").splitlines()]
    assert result["frames"] == 2 and result["events"] == 2
    assert not result["training_eligible"] and not result["world_readiness"]["world_constructed"]
    assert records[0]["structured_event"]["event_type"] == "HP_CHANGED"
    assert records[0]["structured_event"]["rule_event_id"] is None
    action = records[1]["structured_event"]
    assert action["materials"][0]["source_region"] == "SELF_HAND"
    assert action["virtual_use"]["name"] == "杀"
    assert len(records[1]["state_after"]["players"]) == 4
    assert (output / "view.html").is_file()


def test_test_frames_cannot_claim_real_provenance(tmp_path):
    fixture = Path(__file__).resolve().parents[1] / "模拟日志/协作开发/state/synthetic_input.json"
    output = tmp_path / "replay"
    with pytest.raises(ValueError, match="cannot be declared real"):
        replay_observations(fixture, output, provenance="REAL_VIDEO_UNREVIEWED")
    result = json.loads((output / "summary.json").read_text(encoding="utf-8"))
    assert result["status"] == "FAILED" and result["frames"] == 0


def test_viewer_source_text_cannot_escape_json_script(tmp_path):
    (tmp_path / "records.jsonl").write_text(json.dumps({"text": "</script><script>alert('x')</script>"}) + "\n", encoding="utf-8")
    target = write_session_view(tmp_path)
    text = target.read_text(encoding="utf-8")
    assert "</script><script>alert" not in text
    assert "\\u003c/script\\u003e" in text
    with pytest.raises(FileExistsError):
        write_session_view(tmp_path)


def test_calibrated_hand_entry_remains_candidate_in_replay(tmp_path, monkeypatch):
    import screen_bridge.cards
    # Synthetic decoded source isolates entry/adapter/state wiring; decoder PTS
    # and codec behavior have separate generated-video tests above.
    video = tmp_path / "mock-calibration.mkv"
    from screen_bridge.video_source import DecodedFrame
    from screen_bridge.pipeline_contracts import Frame
    packet = DecodedFrame(Frame(session_id="mock", frame_id="mock:00000000", source="VIDEO",
        pts_ns=0, layout_version="wechat_431/1", image_ref="mock.png", width=431, height=788),
        np.zeros((788, 431, 3), np.uint8))
    class Source:
        sha256 = "0" * 64
        path = video
        def __init__(self, *args, **kwargs): pass
        def __enter__(self): return iter_source
        def __exit__(self, *args): pass
        def __next__(self): return next(packets)
    packets = iter((packet,))
    iter_source = Source()
    monkeypatch.setattr("screen_bridge.video_source.VideoSource", Source)
    monkeypatch.setattr(screen_bridge.cards, "read_hand", lambda *args: [dict(left=20, top=640,
        name="杀", suit="club", rank=8, status="RECOGNIZED", rank_error=0.01),
        dict(left=50, top=640, name=None, suit="club", rank=8, status="UNKNOWN", rank_error=0.6)])
    layout = tmp_path / "layout.json"
    layout.write_text(json.dumps(dict(version="wechat_431/1", width=431, height=788,
        regions={"SELF_HAND": [15, 637, 298, 766]})), encoding="utf-8")
    output = tmp_path / "inspect"
    summary = inspect_video(video, layout, output, session_id="mock", hand_owner="P2")
    assert summary["card_readings"] == 2
    assert summary["card_candidates"] == summary["card_unknowns"] == 1
    row = json.loads((output / "frames.jsonl").read_text(encoding="utf-8"))
    assert row["observations"][1]["status"] == "CANDIDATE"
    assert row["observations"][1]["visible_fields"]["owner"] == "P2"
    result = replay_observations(output / "frames.jsonl", tmp_path / "replay", provenance="GENERATED_VIDEO")
    assert result["events"] == 0
