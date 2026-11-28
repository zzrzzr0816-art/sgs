"""Display-only match timeline and counts built from screen evidence."""
from collections import Counter, deque


class MatchTimeline:
    def __init__(self):
        self.reset()

    def reset(self):
        self.sequence = 0
        self.tracks = []
        self.events = deque(maxlen=300)
        self.counts = Counter()
        self.match_revision = getattr(self, 'match_revision', 0) + 1
        self.output = self._snapshot()

    def _snapshot(self):
        return {
            'revision': self.match_revision,
            'events': list(self.events),
            'counts': [{'name': name, 'suit': suit, 'total': count}
                       for (name, suit), count in sorted(
                           self.counts.items(), key=lambda row: (-row[1], row[0]))],
        }

    def _append(self, at, kind, card, target=None):
        self.sequence += 1
        self.events.append({'sequence': self.sequence, 'time': at, 'kind': kind,
                            'name': card['name'], 'suit': card.get('suit'),
                            'rank': card.get('rank'), 'target': target})

    def observe(self, frame, now, own_uses=()):
        changed = False
        at = frame['observed_at']
        for use in own_uses:
            if use['status']=='MATERIAL_LEFT_HAND_AFTER_CLIENT_INPUT':
                self._append(at, 'OWN_MATERIAL_CHANGE', use, use.get('target'))
                changed = True
        self.tracks = [t for t in self.tracks if now-t['at']<=.65]
        touched = set()
        for card in frame.get('public_cards', ()):
            identity = (card.get('name'),card.get('suit'),card.get('rank'))
            if not all(identity):
                continue
            x,y = card['center']
            candidates = [(abs(x-t['x'])+abs(y-t['y']), i)
                          for i,t in enumerate(self.tracks)
                          if i not in touched and t['identity']==identity
                          and abs(x-t['x'])<=34 and abs(y-t['y'])<=34]
            if not candidates:
                touched.add(len(self.tracks))
                self.tracks.append({'identity': identity, 'at': now, 'x': x,'y': y,'frames': 1})
                continue
            _,i = min(candidates)
            touched.add(i)
            track = self.tracks[i]
            track.update(x=x,y=y,at=now,frames=track['frames']+1)
            if track['frames']==2:
                self._append(at, 'PUBLIC_APPEARANCE', card)
                self.counts[identity[:2]] += 1
                changed = True
        if changed:
            self.output = self._snapshot()
        return self.output


class SeatStatusDisplay:
    """Debounce intermittent readings for the console only."""

    def __init__(self):
        self.clear()

    def clear(self):
        self.values={}
        self.pending={}

    def update(self,pid,field,observed,now):
        key=pid,field
        current,last_seen=self.values.get(key,(None,now))
        if observed is None:
            self.pending.pop(key,None)
            if field=='general':
                return current, current is not None and now-last_seen>3.0
            # One missed frame must not blank a row and make the panel jump;
            # only a sustained absence replaces the shown value.
            if now-last_seen>4.0:
                self.values.pop(key,None)
                return None,False
            return current,False
        if observed==current or current is None or observed==[]:
            self.values[key]=(observed,now)
            self.pending.pop(key,None)
            return observed,False
        candidate,count=self.pending.get(key,(None,0))
        count=count+1 if candidate==observed else 1
        if count>=2:
            self.values[key]=(observed,now)
            self.pending.pop(key,None)
            return observed,False
        self.pending[key]=(observed,count)
        return current,False

    def remove_zones(self,pid):
        for field in ('equipment','judge_zone'):
            self.values.pop((pid,field),None)
            self.pending.pop((pid,field),None)
