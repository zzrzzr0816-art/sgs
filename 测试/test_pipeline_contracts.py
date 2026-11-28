import json
import pytest
from 屏幕桥接.pipeline_contracts import (
    Frame, Observation, EvidenceRef, ObservedEvent, ObservedState, Decision,
    Execution, Fact, PlayerSlot, PLAYER_FACT_FIELDS, to_dict,
    validate_observation_frame,
)


def evidence():
    return EvidenceRef(session_id="s", frame_ids=("f",), time_domain="VIDEO_PTS",
                       start_ns=0, end_ns=1)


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


def test_fact_requires_evidence_and_status_rules():
    hp = Fact(field_name="hp", status="CONFIRMED", value=3, evidence=evidence(),
              method="HP_OCR", ruleset_version="r")
    assert hp.usable
    for changes in [dict(evidence=None), dict(ruleset_version=None), dict(value=None)]:
        with pytest.raises(ValueError):
            Fact(**({"field_name": "hp", "status": "CONFIRMED", "value": 3,
                     "evidence": evidence(), "ruleset_version": "r"} | changes))
    with pytest.raises(ValueError):
        Fact(field_name="hp", status="CANDIDATE", evidence=evidence())
    with pytest.raises(ValueError):
        Fact(field_name="hp", status="CONFLICT", evidence=evidence())
    with pytest.raises(ValueError):
        Fact(field_name="armour", status="UNKNOWN")


def test_conflict_blocks_but_keeps_last_value():
    fact = Fact(field_name="hp", status="CONFLICT", value=3, evidence=evidence(),
                reason="画面 3 与已确认伤害后的 2 不一致")
    assert not fact.usable
    slot = PlayerSlot.from_facts("P1", {"hp": fact})
    assert "hp" in slot.blocking_fields
    assert slot.fields["hp"].value == 3
    assert set(PlayerSlot.from_facts("P1").fields) == set(PLAYER_FACT_FIELDS)


def test_player_facts_are_complete_and_detachable():
    slot = PlayerSlot.from_facts("P1", {
        "general": Fact(field_name="general", status="CONFIRMED", value="standard/界典韦",
                        evidence=evidence(), method="PORTRAIT", ruleset_version="r"),
        "hp": Fact(field_name="hp", status="CANDIDATE", candidates=({"value": 3},),
                   evidence=evidence())})
    players = {seat: {"hp": {"status": "UNKNOWN"}} for seat in ("P1", "P2", "P3", "P4")}
    state = ObservedState(session_id="s", revision=1, frame_id="f", players=players,
                          ruleset_version="r", turn={}, phase={}, window={},
                          player_facts={"P1": slot, "P2": PlayerSlot.from_facts("P2"),
                                        "P3": PlayerSlot.from_facts("P3"),
                                        "P4": PlayerSlot.from_facts("P4")})
    assert state.player_facts["P1"].fields["hp"].status == "CANDIDATE"
    payload = to_dict(state)
    assert payload["player_facts"]["P1"]["fields"]["general"]["value"] == "standard/界典韦"
    json.dumps(payload)
    with pytest.raises(ValueError):
        ObservedState(session_id="s", revision=1, frame_id="f", players=players,
                      ruleset_version="r", turn={}, phase={}, window={},
                      player_facts={"P1": PlayerSlot.from_facts("P9")})
    with pytest.raises(ValueError):
        PlayerSlot.from_facts("P1", {"hp": Fact(field_name="armor", status="UNKNOWN")})
