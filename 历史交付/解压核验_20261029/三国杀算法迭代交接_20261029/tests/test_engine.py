import unittest
from copy import deepcopy
from datetime import datetime, timezone, timedelta
from decision_engine import DecisionEngine
from decision_engine.records import parse_records
from decision_engine.rules import normal_draw_count, distance

NOW = datetime(2026, 10, 5, 5, tzinfo=timezone.utc)

def fixture():
    return {"contract_version": "sgs-bridge/0.1", "message_type": "observation", "request_id": "test",
            "match_id": "M1", "session_id": "S1", "observer_player_id": "P1", "observation_revision": 1,
            "observed_at": NOW.isoformat(), "payload": {"input_mode": "native_log", "snapshot_kind": "full",
            "raw_records": [], "context": {"players": {f"P{i}": {"alive": True, "hp": 3, "max_hp": 4,
            "equipment": [], "judgment": [], "skill_state": "none_confirmed_fixture"} for i in range(1, 5)},
            "my_hand": [{"uid": "C1", "name": "杀"}], "response_window": {"active": False},
            "current_phase": "play", "current_player": "P1", "slash_used": 0,
            "seat_order": ["P1", "P2", "P3", "P4"], "teams": [["P1", "P4"], ["P2", "P3"]]}}}

class EngineTests(unittest.TestCase):
    def decide(self, m):
        return DecisionEngine().recommend_latest(m, NOW)["payload"]
    def test_enemy_in_range(self):
        d = self.decide(fixture())
        self.assertEqual(d["action"]["targets"], ["P2"])
        self.assertIsNone(d["estimated_team_win_rate"])
    def test_end_phase_when_only_friendly_target(self):
        m = fixture(); m["payload"]["context"]["seat_order"] = ["P1", "P4", "P2", "P3"]
        m["payload"]["context"]["players"]["P3"]["alive"] = False
        # alive ring now has P2 adjacent, so consume quota instead.
        m["payload"]["context"]["slash_used"] = 1
        self.assertEqual(self.decide(m)["action"]["type"], "end_play_phase")
    def test_keep_peach(self):
        m = fixture(); m["payload"]["context"]["my_hand"][0]["name"] = "桃"
        self.assertEqual(self.decide(m)["action"]["type"], "end_play_phase")
    def test_critical_peach(self):
        m = fixture(); s = m["payload"]["context"]; s["my_hand"][0]["name"] = "桃"; s["players"]["P1"]["hp"] = 1
        self.assertEqual(self.decide(m)["action"]["effective_card_name"], "桃")
    def test_response_semantics(self):
        for op, card in [("use_card", "闪"), ("play_card", "杀")]:
            m = fixture(); s = m["payload"]["context"]; s["my_hand"][0]["name"] = card
            s["response_window"] = {"active": True, "window_id": "W1", "actor": "P1", "required_operation": op,
                "card_name": card, "target": "P1", "remaining": 2, "deadline": (NOW + timedelta(seconds=5)).isoformat()}
            d = self.decide(m)
            self.assertEqual(d["action"]["type"], op)
            self.assertEqual(d["action"]["card_uid"], "C1")
            self.assertEqual(s["slash_used"], 0)
    def test_unknown_window(self):
        m = fixture(); m["payload"]["context"]["response_window"] = {}
        self.assertEqual(self.decide(m)["status"], "need_info")
    def test_missing_hand(self):
        m = fixture(); del m["payload"]["context"]["my_hand"]
        self.assertIsNone(self.decide(m)["action"])
    def test_unknown_general(self):
        m = fixture(); m["payload"]["context"]["players"]["P2"]["skill_state"] = "unknown"
        self.assertEqual(self.decide(m)["status"], "unsupported_rules")
    def test_duplicate_uid(self):
        m = fixture(); m["payload"]["context"]["my_hand"] *= 2
        self.assertEqual(self.decide(m)["status"], "need_info")
    def test_expired_snapshot(self):
        m = fixture(); m["observed_at"] = (NOW - timedelta(seconds=20)).isoformat()
        self.assertEqual(self.decide(m)["status"], "wait_for_sync")
    def test_revision_and_idempotence(self):
        e = DecisionEngine(); m = fixture(); a = e.recommend_latest(m, NOW)
        self.assertEqual(a, e.recommend_latest(m, NOW))
        m["payload"]["context"]["slash_used"] = 1
        self.assertEqual(e.recommend_latest(m, NOW)["payload"]["status"], "wait_for_sync")
        self.assertFalse(e.latest)
    def test_new_window_invalidates(self):
        e = DecisionEngine(); m = fixture(); e.recommend_latest(m, NOW)
        m["observation_revision"] = 2; m["payload"]["context"]["response_window"] = {}
        self.assertEqual(e.recommend_latest(m, NOW)["payload"]["status"], "need_info")
        self.assertFalse(e.latest)
    def test_delta_requests_full(self):
        m = fixture(); m["payload"]["snapshot_kind"] = "delta"
        self.assertEqual(self.decide(m)["status"], "wait_for_sync")
    def test_log_does_not_infer_damage(self):
        m = fixture(); m["payload"]["raw_records"] = [{"record_id": "r1", "line_index": 1, "raw_text": "P2对P1使用了杀", "ocr_confidence": .99}]
        before = deepcopy(m); self.decide(m); self.assertEqual(m, before)
    def test_same_text_distinct_ids_preserved(self):
        rows = [{"record_id": str(i), "line_index": i, "raw_text": "P1打出了杀", "ocr_confidence": .99} for i in range(2)]
        events, unknown = parse_records(rows + rows)
        self.assertEqual(len(events), 2); self.assertFalse(unknown)
    def test_ambiguous_record_not_guessed(self):
        events, unknown = parse_records([{"record_id": "r1", "raw_text": "发动了神秘技能", "ocr_confidence": 1}])
        self.assertFalse(events); self.assertEqual(unknown, ["r1"])
    def test_initial_draw(self):
        self.assertEqual(normal_draw_count(1, True), 1)
        self.assertEqual(normal_draw_count(1, False), 2)
        self.assertEqual(normal_draw_count(4, True), 2)
    def test_distance_alive_ring(self):
        s = fixture()["payload"]["context"]
        self.assertEqual(distance(s, "P1", "P3"), 2)
        s["players"]["P2"]["alive"] = False
        self.assertEqual(distance(s, "P1", "P3"), 1)
    def test_expired_response(self):
        m = fixture(); m["payload"]["context"]["response_window"] = {
            "active": True, "window_id": "w", "actor": "P1", "required_operation": "use_card",
            "card_name": "闪", "target": "P1", "remaining": 1, "deadline": NOW.isoformat()}
        self.assertEqual(self.decide(m)["status"], "wait_for_sync")
    def test_wine_cannot_rescue_teammate(self):
        m = fixture(); s = m["payload"]["context"]; s["players"]["P4"]["hp"] = -1
        s["response_window"] = {"active": True, "window_id": "w", "actor": "P1", "required_operation": "use_card",
            "card_name": "酒", "target": "P4", "remaining": 2, "deadline": (NOW + timedelta(seconds=2)).isoformat()}
        self.assertEqual(self.decide(m)["status"], "unsupported_rules")
    def test_session_actor_switch(self):
        e = DecisionEngine(); m = fixture(); e.recommend_latest(m, NOW)
        m["observation_revision"] = 2; m["observer_player_id"] = "P4"
        self.assertEqual(e.recommend_latest(m, NOW)["payload"]["status"], "wait_for_sync")
    def test_unknown_skill_prevents_future_advice(self):
        e = DecisionEngine(); m = fixture(); e.recommend_latest(m, NOW)
        m["observation_revision"] = 2; m["payload"]["context"]["players"]["P2"]["skill_state"] = "unknown"
        e.recommend_latest(m, NOW)
        m["observation_revision"] = 1
        self.assertEqual(e.recommend_latest(m, NOW)["payload"]["status"], "wait_for_sync")
    def test_unknown_ruleset(self):
        m = fixture(); m["payload"]["context"]["ruleset_profile_id"] = "identity_mode"
        self.assertEqual(self.decide(m)["status"], "unsupported_rules")
    def test_game_over(self):
        m = fixture(); s = m["payload"]["context"]
        s["players"]["P2"]["alive"] = s["players"]["P3"]["alive"] = False
        self.assertEqual(self.decide(m)["status"], "game_over")

if __name__ == "__main__":
    unittest.main()
