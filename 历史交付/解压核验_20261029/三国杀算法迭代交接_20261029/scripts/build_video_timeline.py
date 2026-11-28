"""Build a local video timeline from real decoded frames.

Samples one recording at a fixed interval through ``Trial().frame`` (local
OpenCV + template matching only, zero remote vision calls) and writes the
timeline JSON. Every observation is copied from that frame result: candidate
card readings stay candidates, unknown players stay unknown, and no HP, action,
phase or identity is invented.

Usage:
    python scripts/build_video_timeline.py --output 模拟日志/录像时间线/V01.json
    python scripts/build_video_timeline.py --output out.json --only 40,42
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

SCHEMA = 'video-timeline/1'
SOURCE_KIND = 'REAL_VIDEO_UNREVIEWED'
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Only values the frame result may carry: no action, phase or HP is asserted.
PLAYER_FIELDS = ('id', 'label', 'general_id', 'hp', 'max_hp', 'hand_count',
                 'team', 'in_range', 'equipment')
UNKNOWN = 'UNKNOWN'


def sample_times(start_seconds, end_seconds, step_seconds):
    """Inclusive grid start..end; the count is derived, never hardcoded."""
    times, value = [], start_seconds
    while value <= end_seconds:
        times.append(round(value, 3))
        value += step_seconds
    return times


def seconds_label(value):
    text = ('%.3f' % value).rstrip('0').rstrip('.')
    return text or '0'


def normalize_observations(frame):
    """Copy the frame's candidate card readings verbatim, in order."""
    observations = []
    for row in frame.get('observations') or ():
        face = row.get('face') if isinstance(row.get('face'), dict) else {}
        observations.append(dict(
            name=row.get('name', face.get('name')),
            suit=row.get('suit', face.get('suit')),
            rank=row.get('rank', face.get('rank')),
            status=row.get('status', UNKNOWN),
            bbox=list(row.get('bbox') or ()),
        ))
    return observations


def explicit_unknown(seat):
    """Mark a seat without a confirmed identity; never derived from card names."""
    if seat.get('identity_status') is not None:
        return seat
    if str(seat.get('general_id') or '') == '':
        return dict(seat, identity_status=UNKNOWN,
                    identity_basis='frame_reported_no_identity')
    return dict(seat, identity_status='FRAME_REPORTED')


def normalize_players(frame):
    """Keep all seats, preserve order, keep unknown identities unknown."""
    players, reported = [], frame.get('players') or ()
    for index, row in enumerate(reported, 1):
        seat = {key: row.get(key) for key in PLAYER_FIELDS}
        seat['id'] = seat.get('id') or 'P%d' % index
        players.append(explicit_unknown(seat))
    return players


def player_counts(players):
    unknown = sum(1 for seat in players if seat.get('identity_status') == UNKNOWN)
    return dict(total=len(players), unknown=unknown, known=len(players) - unknown)


def observation_counts(observations):
    candidates = sum(1 for row in observations if row.get('status') == 'CANDIDATE')
    return dict(total=len(observations), candidates=candidates,
                other=len(observations) - candidates)


def build_samples(times, frame_at):
    """One frame call per time point; failures are recorded, never replaced."""
    samples, failures = [], []
    for seconds in times:
        try:
            frame = frame_at(seconds)
        except Exception as exc:
            failures.append(dict(time_seconds=seconds, error=type(exc).__name__,
                                 message=str(exc)))
            continue
        key = frame.get('frame_key')
        observations, players = normalize_observations(frame), normalize_players(frame)
        samples.append(dict(
            time_seconds=seconds, frame_key=key,
            image_url=frame.get('image_url') or ('/frame?id=' + str(key)),
            observations=observations, players=players,
            requested_seconds=frame.get('requested_seconds'),
            actual_seconds=frame.get('actual_seconds'),
            observation_counts=observation_counts(observations),
            player_counts=player_counts(players),
            warnings=list(frame.get('warnings') or ()),
        ))
    return samples, failures


def source_video_name(trial, video_id):
    for video in trial.videos:
        if video['id'] == video_id:
            return video['name']
    return ''


def build_timeline(trial, video_id, start_seconds, end_seconds, step_seconds, only=None):
    times = sample_times(start_seconds, end_seconds, step_seconds)
    if only is not None:
        requested = {round(value, 3) for value in only}
        times = [value for value in times if value in requested]
    samples, failures = build_samples(times, lambda seconds: trial.frame(video_id, seconds))
    return dict(
        schema=SCHEMA,
        video_id=video_id,
        start_seconds=start_seconds,
        end_seconds=end_seconds,
        step_seconds=step_seconds,
        sample_interval_seconds=step_seconds,
        expected_samples=len(sample_times(start_seconds, end_seconds, step_seconds)),
        source_kind=SOURCE_KIND,
        source_video=source_video_name(trial, video_id),
        generated_at=datetime.now(timezone.utc).isoformat(),
        frame_source='screen_bridge.trial_server.Trial.frame',
        model_api_calls=0,
        notes=('本地OpenCV/模板取帧，全部为未复核候选；players 初始未知一律保留 UNKNOWN。'),
        samples=samples,
        failures=failures,
        summary=dict(samples=len(samples), failures=len(failures),
                     failed_times=[row['time_seconds'] for row in failures],
                     observation_candidates=sum(row['observation_counts']['candidates']
                                                for row in samples),
                     observations=sum(row['observation_counts']['total'] for row in samples),
                     players_unknown=sum(row['player_counts']['unknown'] for row in samples),
                     players_total=sum(row['player_counts']['total'] for row in samples)),
    )


def verify_timeline(payload, root=ROOT):
    """Check count, ordering and that every referenced image exists locally."""
    expected = payload['expected_samples']
    samples = payload['samples']
    problems = [] if len(samples) == expected else [
        'sample_count %d != expected %d' % (len(samples), expected)]
    times = [row['time_seconds'] for row in samples]
    if times != sorted(times):
        problems.append('time_seconds not ascending')
    if len(set(times)) != len(times):
        problems.append('duplicate time_seconds')
    for row in samples:
        url = row['image_url']
        if not url.startswith('/frame?id='):
            problems.append('image_url not frame reference at %s' % row['time_seconds'])
            continue
        image = Path(root) / '模拟日志/录像试用' / (url.split('=', 1)[1] + '.jpg')
        if not image.is_file():
            problems.append('missing image for %s' % row['time_seconds'])
    for row in samples:
        unknown = sum(1 for seat in row['players']
                      if seat.get('identity_status') == UNKNOWN)
        if row['players'] and unknown <= 0:
            problems.append('no unknown seat at %s' % row['time_seconds'])
        for seat in row['players']:
            if seat.get('general_id') and seat.get('identity_status') == UNKNOWN:
                problems.append('unknown seat carries general_id at %s' % row['time_seconds'])
    return dict(ok=not problems, problems=problems, expected=expected, got=len(samples))


def main(argv=None):
    parser = argparse.ArgumentParser(description='Build a local video timeline JSON.')
    parser.add_argument('--video', default='V01')
    parser.add_argument('--start', type=float, default=40.0)
    parser.add_argument('--end', type=float, default=110.0)
    parser.add_argument('--step', type=float, default=2.0)
    parser.add_argument('--output', default=str(ROOT / '模拟日志/录像时间线/V01.json'))
    parser.add_argument('--only', default='',
                        help='comma separated seconds; re-tests single samples only')
    parser.add_argument('--verify-only', action='store_true')
    args = parser.parse_args(argv)

    output = Path(args.output)
    if not output.is_absolute():
        output = (ROOT / output).resolve()
    only = [float(part) for part in args.only.split(',') if part.strip()] or None

    if args.verify_only:
        payload = json.loads(output.read_text(encoding='utf-8'))
        report = verify_timeline(payload)
        print(json.dumps(report, ensure_ascii=False))
        return 0 if report['ok'] else 1

    from screen_bridge.trial_server import Trial

    trial = Trial()
    payload = build_timeline(trial, args.video, args.start, args.end, args.step, only)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')

    report = verify_timeline(payload)
    print(json.dumps(dict(output=str(output), summary=payload['summary'],
                          failures=payload['failures'], verification=report),
                     ensure_ascii=False, indent=2))
    return 0 if report['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
