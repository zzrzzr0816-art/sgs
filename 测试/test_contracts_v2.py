import json
from pathlib import Path

import pytest

from sgs_core.state.contracts_v2 import (Event, WorldState, Command, Verification,
                                         SCHEMA)
from sgs_core.state.event_log import EventLog
from sgs_core.state.reconciler import observe, reconciled


def test_event_roundtrip_and_validate():
    ev = Event(seq=0, kind='use_card', seat=2, target_seats=(3,),
               card={'name': '杀'}, status='PROPOSED')
    row = ev.to_dict()
    assert row['schema'] == SCHEMA
    again = Event.from_dict(row)
    assert again.kind == 'use_card'
    assert again.target_seats == (3,)
    assert again.validate() == []
    bad = Event(seq=0, kind='not_a_kind')
    assert bad.validate()


def test_world_state_digest_and_diff():
    a = WorldState(seq=1, stage='PLAY', phase='PLAY', own_seat=3,
                   hand=[{'name': '杀'}], hand_complete=True)
    b = WorldState(seq=2, stage='PLAY', phase='DISCARD', own_seat=3,
                   hand=[{'name': '杀'}, {'name': '闪'}], hand_complete=False)
    assert a.digest() == a.digest()
    assert a.digest() != b.digest()
    changes = b.diff(a)
    assert any('phase' in c for c in changes)
    assert any('hand_count' in c for c in changes)
    assert WorldState.from_dict(a.to_dict()).digest() == a.digest()


def test_event_log_append_confirm_checkpoint(tmp_path):
    log = EventLog(tmp_path)
    seq1 = log.propose('turn_start', seat=3, confidence=0.9)
    seq2 = log.propose('use_card', seat=3, card={'name': '杀'})
    assert (seq1, seq2) == (1, 2)
    log.confirm(seq2, {'evidence_frame': 100})
    events = log.materialized()
    assert events[seq2].status == 'CONFIRMED'
    assert [ev.seq for ev in log.confirmed()] == [seq2]
    log.set_ack(seq2)
    assert log.last_ack() == seq2
    state = WorldState(seq=seq2, stage='PLAY', hand=[{'name': '杀'}])
    log.checkpoint(state)
    loaded = log.load_checkpoint()
    assert loaded is not None and loaded.digest() == state.digest()


def test_reconciler_merges_and_reports_anomalies():
    frame = {
        'stage': 'PLAY', 'own_seat': 3,
        'board': {'SELF': {'hp': 4, 'max_hp': 4, 'general_name': '张辽'},
                  'LEFT': {'hp': 3, 'relationship': 'ENEMY'}},
        'hand': [{'name': '杀', 'status': 'RECOGNIZED', 'center': [30, 730]}],
        'hand_complete': True, 'own_hand_count_badge': 2,
        'controls': [{'label_zh': '结束出牌', 'center': [380, 740]}],
        'requested_response': [], 'selectable_targets': ['LEFT'],
    }
    state, changes = reconciled(frame)
    assert state.stage == 'PLAY'
    assert state.hand_complete is True
    assert state.players[3]['general'] == '张辽'
    assert changes == []
    assert any('hand_count_mismatch' in a for a in state.anomalies)
    frame2 = dict(frame, stage='DISCARD_SELECTION')
    state2, changes2 = reconciled(frame2, state)
    assert state2.version == state.version + 1
    assert any('stage' in c for c in changes2)


def test_command_and_verification_contracts():
    cmd = Command(command_id='c1', kind='USE_CARD', card={'name': '杀'},
                  targets=[2], source='SIMPLE')
    assert cmd.validate() == []
    assert Command(command_id='c2', kind='USE_CARD').validate()
    ver = Verification(command_id='c1', ok=True, visual_changed=True,
                       hand_delta=-1, stage_after='PLAY')
    row = ver.to_dict()
    assert row['schema'] == SCHEMA and row['ok'] is True
