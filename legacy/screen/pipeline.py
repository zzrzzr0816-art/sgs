"""Bounded offline pipeline entry; video frames are never sent to an input device."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from sgs_core.common.pipeline_contracts import CONTRACT_VERSION, to_dict


def _observation_rows(path):
    path = Path(path)
    if path.suffix.lower() == ".json":
        if path.stat().st_size > 8 * 1024 * 1024:
            raise ValueError("JSON input too large; use JSONL")
        rows = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(rows, list):
            raise ValueError("JSON input must be a frame batch list")
        yield from rows
    else:
        with path.open(encoding="utf-8-sig") as stream:
            while line := stream.readline(1024 * 1024 + 1):
                if len(line) > 1024 * 1024:
                    raise ValueError("observation line too large")
                if line.strip():
                    yield json.loads(line)


def local_policy_demo(output, *, case="draw_and_slash"):
    """A runnable authored rule-world example, separate from video recognition."""
    from copy import deepcopy
    import time
    from 决策引擎.offline_play_cases import base, give
    from 决策引擎.deadline import WindowDeadline
    from 决策引擎.local_policy_adapter import LocalPolicyAdapter
    from 世界模型.rule_capabilities import RuleCapabilities
    from sgs_core.common.pipeline_contracts import Frame

    if case not in {"draw_and_slash", "recover_and_slash"}:
        raise ValueError("unknown authored example")
    root = Path(output).resolve()
    root.mkdir(parents=True, exist_ok=False)
    capabilities = RuleCapabilities()
    world = base()
    give(world, "杀")
    if case == "draw_and_slash":
        give(world, "无中生有")
    else:
        world.command("lose_hp", target="P1", amount=1)
        give(world, "桃")
    before = world.digest()
    first = Frame(session_id="authored-policy-demo", frame_id="authored-policy-demo:0",
        source="TEST", capture_monotonic_ns=time.monotonic_ns(), window_id="fixture-play-1",
        layout_version="synthetic-algorithm-window/1", image_ref="synthetic:algorithm-window",
        width=1, height=1)
    deadline = WindowDeadline.from_frame(first, execution_reserve_ns=3_000_000_000)
    adapter = LocalPolicyAdapter(capabilities)
    bindings = dict(session_id=first.session_id, actor="P1", window_id=first.window_id,
        expected_templates={p: v.character.template_id for p, v in world.players.items()})
    task = adapter.begin(world, deadline=deadline, **bindings)
    result = adapter.evaluate(task)
    chosen = adapter.selected_action(task, result, world, **bindings)
    report = {"case": case, "source": "AUTHORED_SYNTHETIC_RULE_WORLD",
        "source_is_user_video": False, "ruleset_version": capabilities.ruleset_version,
        "status": "REJECTED" if chosen is None else "SIMULATED",
        "decision": to_dict(result.decision), "evaluation_audit": to_dict(result.audit),
        "selected_action": chosen, "rule_step_applied": False, "replay_equal": None,
        "real_input_sent": False, "real_game_effect_verified": False,
        "live_ten_second_verified": False, "model_api_calls": 0}
    if chosen is not None:
        trial = deepcopy(world)
        trial.step(chosen)
        report["rule_step_applied"] = True
        report["replay_equal"] = trial.digest() == trial.replay().digest()
    report["source_world_unchanged"] = before == world.digest()
    (root / "result.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {k: v for k, v in report.items() if k not in {"decision", "evaluation_audit"}}


def replay_observations(path, output, *, provenance, max_frames=300):
    """Replay local structured observations; never treat annotations as accuracy."""
    from sgs_core.common.pipeline_contracts import Frame, Observation
    from sgs_core.common.object_tracker import ObjectTracker
    from sgs_core.common.card_identity import CardIdentity
    from sgs_core.state.event_assembler import EventAssembler
    from .observed_state import ObservedStateBuilder
    from sgs_core.common.world_adapter import assess_world_readiness
    from .journal import Journal
    from .pipeline_viewer import write_session_view
    from 世界模型.rule_capabilities import RuleCapabilities

    if provenance not in {"SYNTHETIC_FRAME", "GENERATED_VIDEO", "REAL_VIDEO_UNREVIEWED"}:
        raise ValueError("explicit observation provenance required")
    if type(max_frames) is not int or max_frames < 1:
        raise ValueError("max_frames must be positive")
    destination = Path(output).resolve()
    destination.mkdir(parents=True, exist_ok=False)
    summary = {"contract_version": CONTRACT_VERSION, "mode": "STRUCTURED_OBSERVATION_REPLAY",
        "input_path": str(Path(path).resolve()), "input_provenance": provenance,
        "provenance_basis": "CALLER_DECLARATION_NOT_INDEPENDENT_VERIFICATION",
        "status": "RUNNING", "frames": 0, "events": 0, "complete_input": False,
        "real_recognition_accuracy": None, "live_ten_second_verified": False,
        "training_eligible": False, "input_backend_started": False}
    try:
        capabilities = RuleCapabilities()
        summary["ruleset_version"] = capabilities.ruleset_version
        tracker, identities, assembler = ObjectTracker(), CardIdentity(), EventAssembler()
        builder = ObservedStateBuilder(ruleset_version=capabilities.ruleset_version)
        journal = Journal(destination)
        journal.path.touch(exist_ok=True)
        rows = iter(_observation_rows(path))
        with (destination / "states.jsonl").open("w", encoding="utf-8") as stream:
            while summary["frames"] < max_frames:
                try:
                    row = next(rows)
                except StopIteration:
                    summary["complete_input"] = True
                    break
                if not isinstance(row, dict) or set(row) != {"frame", "observations"}:
                    raise ValueError("frame batch requires only frame and observations")
                frame = Frame(**row["frame"])
                observations = tuple(Observation(**o) for o in row["observations"])
                if frame.source == "TEST" and provenance == "REAL_VIDEO_UNREVIEWED":
                    raise ValueError("TEST frames cannot be declared real video")
                tracks = tracker.update(frame, observations)
                constraints = identities.constrain(tracks)
                events = assembler.assemble(frame, observations)
                state = builder.update(frame, observations, events=events, card_constraints=constraints)
                for event in events:
                    journal.append_structured(event, state)
                readiness = assess_world_readiness(state)
                stream.write(json.dumps({"frame": to_dict(frame), "tracks": to_dict(tracks),
                    "state": to_dict(state), "world_readiness": readiness}, ensure_ascii=False) + "\n")
                summary["frames"] += 1
                summary["events"] += len(events)
                summary["world_readiness"] = readiness
        summary["status"] = "READY_FOR_REVIEW"
        summary["stop_reason"] = "EOF" if summary["complete_input"] else "FRAME_LIMIT"
    except Exception as error:
        summary.update(status="FAILED", error_type=type(error).__name__, error=str(error))
        raise
    finally:
        (destination / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_session_view(destination)
    return summary


def inspect_video(path, layout_path, output, *, session_id, max_frames=300,
                  hand_owner=None, hand_region="SELF_HAND", start_pts_ns=0):
    """Save timestamped region-change observations, without inventing game events."""
    from .video_source import VideoSource
    from .scene_layout import SceneLayout
    from .region_observer import RegionObserver

    if type(max_frames) is not int or max_frames <= 0:
        raise ValueError("max_frames must be positive")
    if type(start_pts_ns) is not int or start_pts_ns < 0:
        raise ValueError("start_pts_ns must be nonnegative integer nanoseconds")
    layout = SceneLayout(**json.loads(Path(layout_path).read_text(encoding="utf-8-sig")))
    backend = None
    if hand_owner is not None:
        from .vision_backends.recording_layout import RecordingHandBackend, V01_LAYOUT_VERSION
        if layout.version == V01_LAYOUT_VERSION:
            if hand_region != "SELF_HAND":
                raise ValueError("recording hand region must be SELF_HAND")
            backend = RecordingHandBackend(owner=hand_owner)
        else:
            from .vision_backends import CalibratedHandBackend
            backend = CalibratedHandBackend(owner=hand_owner, region=hand_region)
    destination = Path(output).resolve()
    destination.mkdir(parents=True, exist_ok=False)
    summary = {
        "contract_version": CONTRACT_VERSION, "session_id": session_id,
        "mode": "OFFLINE_VIDEO_REGION_INSPECTION", "status": "RUNNING",
        "frames": 0, "observation_count": 0, "complete_video": False,
        "game_events_inferred": 0, "real_recognition_accuracy": None,
        "live_ten_second_verified": False, "input_backend_started": False,
        "network_audit_scope": "CURRENT_PYTHON_PROCESS; VIDEO_DECODERS_USE_LOCAL_FILES_ONLY",
        "card_readings": 0, "card_candidates": 0, "card_unknowns": 0,
        "hand_owner": hand_owner,
        "hand_owner_basis": "CALLER_BINDING_NOT_AUTOMATICALLY_VERIFIED" if hand_owner else None,
        "requested_start_pts_ns": start_pts_ns, "skipped_prefix_frames": 0,
        "complete_requested_range": False, "first_processed_pts_ns": None,
        "last_processed_pts_ns": None,
    }
    try:
        observer = RegionObserver(layout)
        with VideoSource(path, session_id=session_id, layout_version=layout.version) as source:
            summary["video_sha256"] = source.sha256
            summary["video_path"] = str(source.path)
            with (destination / "frames.jsonl").open("w", encoding="utf-8") as stream:
                while summary["frames"] < max_frames:
                    try:
                        packet = next(source)
                    except StopIteration:
                        summary["complete_requested_range"] = True
                        summary["complete_video"] = summary["skipped_prefix_frames"] == 0
                        break
                    if packet.frame.time_ns < start_pts_ns:
                        summary["skipped_prefix_frames"] += 1
                        continue
                    observations = observer.observe(packet)
                    if backend is not None:
                        from .vision_backends import observe_local
                        cards = observe_local(backend, packet, layout)
                        observations += cards
                        summary["card_readings"] += len(cards)
                        summary["card_candidates"] += sum(o.status == "CANDIDATE" for o in cards)
                        summary["card_unknowns"] += sum(o.status == "UNKNOWN" for o in cards)
                    stream.write(json.dumps({"frame": to_dict(packet.frame),
                        "observations": to_dict(observations)}, ensure_ascii=False) + "\n")
                    summary["frames"] += 1
                    summary["observation_count"] += len(observations)
                    if summary["first_processed_pts_ns"] is None:
                        summary["first_processed_pts_ns"] = packet.frame.time_ns
                    summary["last_processed_pts_ns"] = packet.frame.time_ns
        if summary["frames"] == 0:
            raise ValueError("no_frames_in_requested_range")
        summary["status"] = "READY_FOR_REVIEW"
        summary["stop_reason"] = "EOF" if summary["complete_requested_range"] else "FRAME_LIMIT"
    except Exception as error:
        summary.update(status="FAILED", error_type=type(error).__name__, error=str(error))
        raise
    finally:
        (destination / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description="本地录像与结构化规则核验；不采屏、不点击、不调用远端模型")
    commands = parser.add_subparsers(dest="command", required=True)
    video = commands.add_parser("inspect-video", help="保存录像PTS与区域变化，尚不推断对局动作")
    video.add_argument("--video", required=True, type=Path)
    video.add_argument("--layout", required=True, type=Path)
    video.add_argument("--output", required=True, type=Path, help="新目录，防止覆盖已有证据")
    video.add_argument("--session", required=True)
    video.add_argument("--max-frames", type=int, default=300)
    video.add_argument("--hand-owner", choices=("P1", "P2", "P3", "P4"),
                       help="显式绑定手牌持有者，启用431×788旧校准识别，结果仅候选")
    video.add_argument("--hand-region", default="SELF_HAND")
    video.add_argument("--start-pts-ns", type=int, default=0,
                       help="跳过此原始录像PTS之前的帧；仍顺序解码，不按FPS补算")
    capabilities = commands.add_parser("capabilities", help="导出实际运行规则能力，非当前合法动作")
    capabilities.add_argument("--output", required=True, type=Path)
    replay = commands.add_parser("replay", help="回放结构化画面观察并生成四人状态与证据查看页")
    replay.add_argument("--input", required=True, type=Path)
    replay.add_argument("--output", required=True, type=Path)
    replay.add_argument("--provenance", required=True,
                        choices=("SYNTHETIC_FRAME", "GENERATED_VIDEO", "REAL_VIDEO_UNREVIEWED"))
    replay.add_argument("--max-frames", type=int, default=300)
    demo = commands.add_parser("local-policy-demo", help="完整合法根的本地启发式与规则一步回放；仅合成局面")
    demo.add_argument("--case", choices=("draw_and_slash", "recover_and_slash"), default="draw_and_slash")
    demo.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    from 决策引擎.offline_guard import no_network
    with no_network() as audit:
        if args.command == "inspect-video":
            result = inspect_video(args.video, args.layout, args.output,
                session_id=args.session, max_frames=args.max_frames,
                hand_owner=args.hand_owner, hand_region=args.hand_region,
                start_pts_ns=args.start_pts_ns)
        elif args.command == "replay":
            result = replay_observations(args.input, args.output,
                provenance=args.provenance, max_frames=args.max_frames)
        elif args.command == "local-policy-demo":
            result = local_policy_demo(args.output, case=args.case)
        else:
            from 世界模型.rule_capabilities import RuleCapabilities
            result = RuleCapabilities().report()
            with args.output.open("x", encoding="utf-8") as stream:
                json.dump(result, stream, ensure_ascii=False, indent=2)
            result = {"output": str(args.output.resolve()), "counts": result["counts"]}
    print(json.dumps({"result": result, "network": audit}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
