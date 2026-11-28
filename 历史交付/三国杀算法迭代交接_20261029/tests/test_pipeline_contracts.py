import json
import pytest
from screen_bridge.pipeline_contracts import (
    Frame, Observation, EvidenceRef, ObservedEvent, ObservedState, Decision,
    Execution, to_dict, validate_observation_frame,
)


def frame(**changes):
    return Frame(**(dict(session_id="s", frame_id="f", source="VIDEO", pts_ns=0,
                        layout_version="l", image_ref="local.png", width=100, height=100) | changes))


def decision(**changes):
    return Decision(**(dict(session_id="s", decision_id="d", state_revision=1,
        ruleset_version="r", planner_version="p", actor="P1", window_id="w",
        legal_action_ids=("a", "b"), selected_action_id="a", evaluated_count=1,
        root_complete=False, window_first_seen_monotonic_ns=100,
        deadline_monotonic_ns=10_000_000_100, conditions={}) | changes))


def test_no_clock_mixing():
    assert frame().time_domain == "VIDEO_PTS"
    for changes in [dict(capture_monotonic_ns=1), dict(pts_ns=None), dict(source="LIVE")]:
        with pytest.raises(ValueError):
            frame(**changes)


def test_nested_freeze_and_detached_serialization():
    players = {f"P{i}": {"hp": {"status": "UNKNOWN", "value": None}} for i in range(1, 5)}
    state = ObservedState(session_id="s", revision=0, frame_id="f", players=players,
                          ruleset_version="r", turn={}, phase={}, window={})
    players["P1"]["hp"]["value"] = 4
    assert state.players["P1"]["hp"]["value"] is None
    with pytest.raises(TypeError):
        state.players["P1"]["hp"]["value"] = 3
    output = to_dict(state)
    output["players"]["P1"]["hp"]["value"] = 2
    assert state.players["P1"]["hp"]["value"] is None
    json.dumps(to_dict(state))


def test_observation_boundary_and_reference():
    obs = Observation(session_id="s", frame_id="f", observation_id="o", region="hand",
        object_type="CARD", bbox=(0, 0, 10, 10), status="CANDIDATE", method="TEMPLATE",
        visible_fields={}, candidates=({"name": "杀", "template_score": 0.8},))
    validate_observation_frame(obs, frame())
    with pytest.raises(ValueError):
        validate_observation_frame(obs, frame(frame_id="other"))
    with pytest.raises(ValueError):
        validate_observation_frame(obs, frame(width=5))


def test_uncertain_hp_change_does_not_assert_damage():
    evidence = EvidenceRef(session_id="s", frame_ids=("f",), time_domain="VIDEO_PTS", start_ns=0, end_ns=1)
    event = ObservedEvent(session_id="s", event_id="e", event_type="HP_CHANGE_OBSERVED",
        evidence=evidence, status="CANDIDATE", fields={"delta": -1})
    assert event.rule_event_id is None
    with pytest.raises(ValueError):
        ObservedEvent(session_id="s", event_id="e", event_type="HP_CHANGE_OBSERVED",
            evidence=evidence, status="CANDIDATE", rule_event_id="DAMAGE_APPLY")
    with pytest.raises(ValueError):
        ObservedEvent(session_id="s", event_id="e", event_type="UNKNOWN", evidence=evidence,
            status="CONFIRMED", rule_event_id="INVENTED")


@pytest.mark.parametrize("changes", [dict(root_complete=True), dict(selected_action_id="c"),
    dict(evaluated_count=3), dict(deadline_monotonic_ns=10_000_000_101),
    dict(deadline_monotonic_ns=100)])
def test_bad_decision_rejected(changes):
    with pytest.raises(ValueError):
        decision(**changes)


def test_deadline_and_revision_invalidate():
    args = dict(session_id="s", state_revision=1, ruleset_version="r", window_id="w",
                legal_action_ids=("a", "b"), now_monotonic_ns=101)
    assert decision().is_current(**args)
    for changes in [dict(state_revision=2), dict(ruleset_version="r2"), dict(window_id="w2"),
                    dict(now_monotonic_ns=10_000_000_100), dict(legal_action_ids=("a",))]:
        assert not decision().is_current(**(args | changes))


def test_dry_run_cannot_claim_effect():
    base = dict(session_id="s", execution_id="x", decision_id="d", window_id="w",
                frame_id="f", layout_version="l", dry_run=True)
    assert Execution(**base, status="SIMULATED").status == "SIMULATED"
    with pytest.raises(ValueError):
        Execution(**base, status="CONFIRMED")


def test_malformed_nested_payloads_rejected():
    evidence = EvidenceRef(session_id="s", frame_ids=("f",), time_domain="VIDEO_PTS", start_ns=0, end_ns=1)
    for changes in [dict(materials=("invented",)), dict(virtual_use="杀"), dict(fields=[])]:
        with pytest.raises(ValueError):
            ObservedEvent(**(dict(session_id="s", event_id="e", event_type="ACTION",
                evidence=evidence, status="CONFIRMED") | changes))
    with pytest.raises(ValueError):
        decision(root_complete="false")
    with pytest.raises(ValueError):
        decision(conditions=[])
