"""Evidence-boundary tests for the local trial server (Trial class).

The recorded frame is only a candidate source; the snapshot handed to the
advisor stays a human correction. These tests target the boundaries the
advisor tests do not cover: unknown frame keys, real local decoding of V01,
provenance binding between recorded frame and saved advice, and rejection
after the source video changes.
"""
import hashlib
import json
import shutil
from pathlib import Path

import pytest

from screen_bridge import trial_server
from screen_bridge.trial_server import ROOT, Trial


def snapshot(frame_key):
    names = ('刘备', '关羽', '孙权', '张飞')
    return dict(frame_key=frame_key, confirmed=True, phase='PLAY', slash_used=0, wine_used=0,
        hand=[dict(name='杀', suit='club', rank=6, confirmed=True)],
        players=[dict(id=f'P{i}', general_id=names[i - 1], label=names[i - 1], hp=4, max_hp=4,
            hand_count=1 if i == 1 else 3, team=0 if i in (1, 4) else 1,
            in_range=i == 2, equipment=[])
            for i in range(1, 5)])


@pytest.fixture(scope='module')
def trial(tmp_path_factory):
    return Trial(output=tmp_path_factory.mktemp('trial-output'))


@pytest.fixture(scope='module')
def recorded(trial):
    """One real decode of the first local video (V01)."""
    response = trial.frame('V01', 200.0)
    return response, trial


def test_unknown_frame_key_produces_no_advice(trial, tmp_path):
    for key in (None, 'deadbeef' * 4, 'V01', '../../模拟日志/录像试用/x'):
        with pytest.raises(ValueError) as excinfo:
            trial.recommend(snapshot(key))
        assert '重新读取画面' in str(excinfo.value)
    # Frames are only issued by a real decode of a listed video.
    for video_id in ('V99', '', 'v01'):
        with pytest.raises(ValueError) as excinfo:
            trial.frame(video_id, 0.0)
        assert '录像不存在' in str(excinfo.value)
    # A key that was never issued must not create a saved advice artifact either.
    saved = [p for p in Path(trial.output).glob('*.advice-*.json')]
    assert saved == []


def test_source_binding_between_recorded_frame_and_saved_advice(trial, recorded, tmp_path):
    response, trial = recorded
    payload = snapshot(response['frame_key'])
    result = trial.recommend(payload)
    provenance = result['provenance']
    assert provenance['video_id'] == response['video_id'] == 'V01'
    assert provenance['image_path'].endswith(response['frame_key'] + '.jpg')
    assert provenance['manual_correction_source'] == 'USER_EDITED_SNAPSHOT'
    assert provenance['manual_confirmed'] is True
    saved = json.loads(Path(result['saved_path']).read_text(encoding='utf-8'))
    assert saved['provenance'] == provenance
    # The saved artifact records exactly the human snapshot that was submitted.
    assert saved['manual_snapshot'] == payload
    assert len(provenance['video_sha256']) == 64


def test_source_change_detection_covers_mtime_and_size(tmp_path):
    """Scope: `recommend()` re-stats the source and compares size/mtime_ns only.

    It never re-reads the bytes and never consults the hash cache, so this test
    simulates the change it means to check: an in-place rewrite that keeps the
    size and moves mtime_ns.
    """
    source = tmp_path / 'simulated-source.mp4'
    original = sorted((ROOT / 'video').glob('*.mp4'))[0]
    shutil.copyfile(original, source)
    trial = Trial(output=tmp_path / 'out')
    trial.paths['VXX'] = source
    trial.videos.append(dict(id='VXX', name=source.name, width=432, height=960,
        duration=1.0, supported_layout=False))
    try:
        response = trial.frame('VXX', 0.0)
        trial.recommend(snapshot(response['frame_key']))  # unchanged copy: accepted
        recorded = trial.frames[response['frame_key']]['provenance']['source_stat']
        data = bytearray(source.read_bytes())
        data[-1] ^= 0xFF
        source.write_bytes(bytes(data))
        assert source.stat().st_size == recorded[0]
        assert source.stat().st_mtime_ns != recorded[1]
        with pytest.raises(ValueError) as excinfo:
            trial.recommend(snapshot(response['frame_key']))
        assert '源录像已变化' in str(excinfo.value)
        assert sorted((ROOT / 'video').glob('*.mp4'))[0] == original
    finally:
        trial.paths.pop('VXX', None)
        trial.videos[:] = [v for v in trial.videos if v['id'] != 'VXX']


def test_decoded_candidates_stay_unconfirmed(trial, recorded):
    response, trial = recorded
    assert response['video_id'] == 'V01'
    assert response['actual_seconds'] > 0
    assert response['observations'], 'V01 在 200 秒处应能读出候选（用于验证候选状态）'
    for row in response['observations']:
        # A candidate may carry a name/suit/rank, but it is never a confirmed fact
        # and the frame response never publishes it as a hand card.
        assert row['status'] in ('CANDIDATE', 'UNKNOWN')
        assert row['status'] != 'CONFIRMED'
    for player in response['players']:
        assert player['general_id'] == '' and player['hp'] is None and player['team'] is None
    assert '候选' in response['warnings'][0]
    # The frame response hands a candidate over as a candidate: no confirmation
    # flag to forward, and the reviewer's own fields are what carry one.
    recognized = [row for row in response['observations'] if row['name']]
    assert recognized, 'V01 在 200 秒处应至少给出一个带牌名的候选'
    for row in recognized:
        assert 'confirmed' not in row
        assert set(row) == {'name', 'suit', 'rank', 'status', 'bbox'}

    def body_with(hand):
        body = snapshot(response['frame_key'])
        body['hand'] = hand
        body['players'][0]['hand_count'] = len(hand)
        return body

    # Forwarding the candidate rows as they arrived is refused: the reviewer
    # never marked them, so nothing may treat them as confirmed hand cards.
    for hand in ([dict(row) for row in recognized],
                 [dict(row, confirmed=False) for row in recognized]):
        with pytest.raises(ValueError) as excinfo:
            trial.recommend(body_with(hand))
        assert '人工确认' in str(excinfo.value)
    # The same recognition accepted only after the reviewer typed the fields in.
    as_reviewed = [dict(name=row['name'], suit=row['suit'], rank=row['rank'], confirmed=True)
        for row in recognized]
    accepted = trial.recommend(body_with(as_reviewed))
    assert [c['name'] for c in accepted['manual_snapshot']['hand']] == \
        [row['name'] for row in recognized]
    # A card name the decoder produced for another layout must not order advice
    # without review: it is only a name the reviewer chose, and the audit says so.
    assert accepted['evaluation_audit']['score_kind'] == 'HEURISTIC_NOT_WIN_PROBABILITY'
    result = trial.recommend(snapshot(response['frame_key']))
    assert result['provenance']['manual_confirmed'] is True
    assert result['provenance']['manual_correction_source'] == 'USER_EDITED_SNAPSHOT'
    # The recognized candidate above must not turn into a confirmed fact on the way out.
    assert response['observations'][0]['name'] not in [c['name'] for c in result['manual_snapshot']['hand']]
    assert [c['name'] for c in result['manual_snapshot']['hand']] == ['杀']
    for player in result['manual_snapshot']['players']:
        assert player['general_id'] in ('刘备', '关羽', '孙权', '张飞')


def test_confirmation_is_the_only_route_to_advice(trial, recorded):
    """Candidates from the same recorded frame are rejected while unconfirmed."""
    response, trial = recorded
    as_candidate = snapshot(response['frame_key'])
    as_candidate['hand'][0]['confirmed'] = False
    with pytest.raises(ValueError) as excinfo:
        trial.recommend(as_candidate)
    assert '人工确认' in str(excinfo.value)
    by_video_only = snapshot(response['frame_key'])
    by_video_only['confirmed'] = False
    with pytest.raises(ValueError) as excinfo:
        trial.recommend(by_video_only)
    assert '核对当前画面' in str(excinfo.value)


def test_selected_frame_never_reaches_later_lookups(trial, recorded, tmp_path):
    for key in ('0' * 31 + 'Z', '../../模拟日志/录像试用/x', ''):
        with pytest.raises(ValueError):
            trial.recommend(snapshot(key))


def test_provenance_uses_decoder_reported_offsets(trial, recorded):
    response, trial = recorded
    provenance = trial.frames[response['frame_key']]['provenance']
    assert provenance['requested_seconds'] == 200.0
    assert provenance['timestamp_kind'] == 'DECODER_REPORTED_SEEK_APPROXIMATE'
    assert provenance['source'] == 'USER_PROVIDED_LOCAL_VIDEO'
    assert provenance['model_api_calls'] == 0
    assert provenance['source_stat'][0] > 0
    # The saved image is the decoded frame itself; its hash must match the file on disk.
    import hashlib
    image = Path(provenance['image_path'])
    assert image.parent == Path(trial.output)
    assert hashlib.sha256(image.read_bytes()).hexdigest() == provenance['image_sha256']


def frame_cap_trial(monkeypatch, tmp_path):
    """A Trial whose only video is a temp copy, with `cards.ROOT` kept on the repo.

    `Trial` discovers videos through `trial_server.ROOT`, while the card reader
    loads its glyph profile from `cards.ROOT`. Pointing both at the temp tree
    silently drops the profile, so only the video root is redirected.
    """
    monkeypatch.setattr(trial_server, 'ROOT', tmp_path)
    (tmp_path / 'video').mkdir()
    (tmp_path / '模拟日志').mkdir()
    shutil.copyfile(sorted((ROOT / 'video').glob('*.mp4'))[0], tmp_path / 'video' / 'v01.mp4')
    return Trial(output=tmp_path / 'out')


def test_saved_evidence_survives_memory_eviction(monkeypatch, tmp_path):
    """Drive the real cap with one decode instead of decoding 65 times.

    The table is filled to the cap, then one real decode runs: the oldest
    in-memory entry is dropped, the new frame is usable both from memory and
    from the file the decode wrote, and a frame lost from memory cannot be
    recommended any more.
    """
    trial = frame_cap_trial(monkeypatch, tmp_path)
    assert [v['id'] for v in trial.videos] == ['V01']
    with trial.lock:
        for index in range(64):
            key = f'placeholder-{index:02d}'
            trial.frames[key] = dict(provenance=dict(video_path='unused.mp4', source_stat=[0, 0]),
                response=dict(frame_key=key))
        assert len(trial.frames) == 64

    response = trial.frame('V01', 200.0)
    assert len(trial.frames) == 64
    assert 'placeholder-61' in trial.frames
    assert 'placeholder-00' not in trial.frames
    # The new frame is the one that produced real evidence, in memory and on disk.
    assert trial.frames[response['frame_key']]['provenance']['source_stat'][0] > 0
    evidence = trial.output / f"{response['frame_key']}.frame.json"
    assert evidence.is_file(), '解码后必须写出帧证据文件'
    on_disk = json.loads(evidence.read_text(encoding='utf-8'))
    assert on_disk['response'] == response
    assert on_disk['provenance']['image_path'].endswith(response['frame_key'] + '.jpg')
    assert (trial.output / f"{response['frame_key']}.jpg").is_file()
    # A frame that only lives in the in-memory table is not a video-backed frame.
    with pytest.raises(ValueError) as excinfo:
        trial.recommend(snapshot('placeholder-00'))
    assert '当前帧已失效' in str(excinfo.value)
    # The surviving frame still takes the full confirm-and-recommend path.
    result = trial.recommend(snapshot(response['frame_key']))
    assert result['provenance']['video_sha256'] == on_disk['provenance']['video_sha256']
    assert Path(result['saved_path']).is_file()


def test_evicted_frame_file_evidence_is_readable_after_eviction(monkeypatch, tmp_path):
    """The frame the cap evicts keeps its file evidence; only memory loses it."""
    trial = frame_cap_trial(monkeypatch, tmp_path)
    first = trial.frame('V01', 0.0)
    with trial.lock:
        # Fill the table to the cap around the real frame, so the next decode
        # has to evict `first` itself.
        trial.frames.update({f'synthetic-{i:02d}': dict(
            provenance=dict(video_path='unused.mp4', source_stat=[0, 0]),
            response=dict(frame_key=f'synthetic-{i:02d}')) for i in range(63)})
        assert len(trial.frames) == 64
        assert first['frame_key'] in trial.frames
    second = trial.frame('V01', 10.0)
    with trial.lock:
        assert len(trial.frames) == 64
        assert first['frame_key'] not in trial.frames, '第 65 条真实帧应淘汰最早插入的帧'
        assert second['frame_key'] in trial.frames
    saved = trial.output / f"{first['frame_key']}.frame.json"
    assert saved.is_file(), '被淘汰帧的落盘证据必须保留'
    assert json.loads(saved.read_text(encoding='utf-8'))['response'] == first
    assert (trial.output / f"{first['frame_key']}.jpg").is_file()
    with pytest.raises(ValueError) as excinfo:
        trial.recommend(snapshot(first['frame_key']))
    assert '当前帧已失效' in str(excinfo.value)


def test_forged_provenance_and_manual_snapshot_cannot_replace_server_evidence(trial, recorded):
    """Client-supplied provenance/manual_snapshot keys are ignored, never echoed."""
    response, trial = recorded
    body = snapshot(response['frame_key'])
    # A client editing a previous response body and posting it back.
    body['provenance'] = dict(video_id='FORGED', image_path='C:/fake.jpg', video_sha256='0' * 64,
        model_api_calls=999, manual_correction_source='CLIENT')
    body['manual_snapshot'] = {'players': [{'template_id': 'OLD'}]}
    result = trial.recommend(body)
    provenance = result['provenance']
    assert provenance['video_id'] == response['video_id'] == 'V01'
    assert provenance['image_path'].endswith(response['frame_key'] + '.jpg')
    assert provenance['video_sha256'] != '0' * 64 and len(provenance['video_sha256']) == 64
    assert provenance['model_api_calls'] == 0
    assert provenance['manual_correction_source'] == 'USER_EDITED_SNAPSHOT'
    assert provenance['source'] == 'USER_PROVIDED_LOCAL_VIDEO'
    assert result['manual_snapshot']['players'][0]['general_id'] == '刘备'
    assert result['manual_snapshot']['players'][0]['label'] == '刘备'
    # The echo keeps the client's own review fields and none of the reserved ones.
    reserved = ('provenance', 'manual_snapshot')
    assert {k: v for k, v in result['manual_snapshot'].items() if k not in reserved} == \
        {k: v for k, v in body.items() if k not in reserved}
    saved = json.loads(Path(result['saved_path']).read_text(encoding='utf-8'))
    assert saved['provenance'] == provenance
    assert saved['manual_snapshot'] == result['manual_snapshot']
