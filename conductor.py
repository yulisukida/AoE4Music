"""Musical scheduling for a single civilization. No wall clock, UI or I/O."""
import random
from dataclasses import dataclass


# Fractions within each age. The budget selects a window. Actual changes follow
# the currently playing music. The four layers use the panel's existing names.
EXP, TENSE, BATTLE, PEAK = 'exp', 'tens', 'tens_comb', 'tens_comb_rare'
SYMPHONY = (
    ((.58, TENSE), (.79, EXP)),
    ((.32, TENSE), (.56, BATTLE), (.77, TENSE), (.87, EXP)),
    ((.22, TENSE), (.41, BATTLE), (.64, EXP), (.78, TENSE), (.90, EXP)),
    ((.19, TENSE), (.37, BATTLE), (.56, PEAK), (.74, BATTLE), (.83, TENSE), (.91, EXP)),
)
PEACE = ((.65, TENSE), (.78, EXP))
WAR = ((.14, TENSE), (.23, BATTLE), (.35, PEAK), (.46, BATTLE),
       (.56, TENSE), (.66, BATTLE), (.77, PEAK), (.87, TENSE), (.94, EXP))
TOUR = ((.28, TENSE), (.52, BATTLE), (.78, EXP))
PRESETS = {'short': 360, 'standard': 1140, 'long': 2160}
AGE_SHARES = (.10, .20, .30, .40)
# Segment targets per civilization. Expect up to three more segments on a
# short tour so that even a seven-list Dark Age is covered completely.
TOUR_SEGMENTS = {'short':40, 'standard':70, 'long':120}


@dataclass(frozen=True)
class _Visit:
    age: int
    playlist: int
    seconds: float
    layers: tuple
    rotations: tuple


def _program(audit, civ, style, length, rng, rotate):
    """Visit one list per age, or each distinct loop container once on tour."""
    total = PRESETS[length]
    lists = [audit['civs'][civ][str(age)]['lists'] for age in range(1, 5)]
    seen = set()
    for age, (options, weight) in enumerate(zip(lists, AGE_SHARES), 1):
        unique = {}
        for number in sorted(options, key=int):
            unique.setdefault(options[number]['container'], int(number))
        if style == 'tour':
            available = [key for key in unique if key not in seen]
            # Mongols have the same music tree for III and IV. Leave half for IV.
            if age == 3 and set(unique) == {v['container'] for v in lists[3].values()}:
                available = available[:(len(available) + 1) // 2]
            selected = [unique[key] for key in available]
            seen.update(available)
        else:
            choices = [n for key,n in unique.items() if key not in seen] or list(unique.values())
            selected = [1 if age == 1 and not rotate else rng.choice(choices)]
        for index, number in enumerate(selected):
            seconds = total * weight
            if style == 'symphony':
                cues = SYMPHONY[age-1]
            elif style == 'peace':
                cues = PEACE
            elif style == 'war':
                cues = WAR
            elif style == 'simulation':
                # Unpredictable engagements, with a quiet opening and recovery.
                first = rng.uniform(.20, .44)
                cues = [(first, TENSE), (first + .11, BATTLE)]
                if rng.random() < age / 5:
                    cues.append((first + .22, PEAK))
                cues.extend(((first + .32, TENSE), (first + .43, EXP)))
            elif style == 'tour':
                # Budget per age, not per list. The Dark Age often has more
                # lists than III or IV. Always visit every distinct container.
                count, extra = divmod(round(TOUR_SEGMENTS[length]*weight),len(selected))
                seconds = max(1,count + (index < extra)) * 60
                cues = TOUR
            else:
                raise ValueError(f'Unknown style: {style}')
            allowed = options[str(number)]['layers']
            layers = tuple((at, key) for at, key in ((0, EXP), *cues) if key in allowed)
            rotations = []
            if style != 'tour':
                seen.add(options[str(number)]['container'])
                if rotate:
                    # Multiple numbered buttons may reference a single loop.
                    # Draw without replacement, also across shared age trees.
                    pool = [(key,n) for key,n in unique.items() if key not in seen]
                    rng.shuffle(pool)
                    limit = {'short':1, 'standard':2, 'long':3}[length]
                    if age == 1:limit = 1
                    if age == 3 and set(unique) == {v['container'] for v in lists[3].values()}:
                        limit = 1
                    for key,n in pool[:limit]:
                        rotations.append(n)
                        seen.add(key)
            yield _Visit(age, number, seconds, layers, tuple(rotations))


class Conductor:
    """One action per tick. Open age I in exploration on self.playlist.

    elapsed_seconds is cumulative *unpaused* time since this civilization began.
    Dispatch each returned action once. For 'upgrade', submit self.playlist with
    the native age event. A dispatch failure should stop this program.
    """

    def __init__(self, audit, civ, style='symphony', length='standard', *, rng=None, rotate=None):
        self.civ, self.style, self.length = civ, style, length
        self.rotate = style=='simulation' if rotate is None else rotate
        self._visits = list(_program(audit, civ, style, length, rng or random.Random(), self.rotate))
        self.target_seconds = round(sum(v.seconds for v in self._visits))
        self.phase, self.layer = 'playing', EXP
        self._last_status = {}
        self._started = False
        self._begin_visit(0, 0)

    def _begin_visit(self, index, now):
        self._index = index
        visit = self._visits[index]
        self.age, self.playlist = visit.age, visit.playlist
        self._segment_goal = int(visit.seconds/60)
        self._since = self._last_change = self._boundary_time = now
        self._segments = 0
        self._rotated = 0

    def _advance(self, now, remaining):
        if self._index + 1 == len(self._visits):
            self.phase = 'outro'
            self._tail_since = None
            self._end_exits = self._last_status.get('exits',0)
            # Allow the current phrase to finish plus the authored ending.
            self._deadline = now + max(45, min(remaining + 35, 145))
            return 'outro', None
        age = self.age
        self._begin_visit(self._index + 1, now)
        if self.age != age:
            return 'upgrade', self.age
        return 'playlist', self.playlist

    def _finish(self):
        self.phase = 'done'
        return 'next', None

    def resync(self,status,elapsed_seconds):
        # Ignore bar and segment counts accumulated while progression was held.
        self._last_status=status.copy()
        self._boundary_time=elapsed_seconds

    def tick(self, status, elapsed_seconds):
        if self.phase == 'done' or status.get('paused') or not status.get('ok', True):
            return None
        now = elapsed_seconds
        if not status.get('playing_id'):
            # Ignore an idle snapshot queued before the opening event.
            return self._finish() if self._started or now >= 8 else None
        self._started = True
        if status.get('fading') and self.phase != 'fading':
            self.phase, self._deadline = 'fading', now + 6
        if self.phase == 'fading':
            return self._finish() if now >= self._deadline else None
        if self.phase == 'outro':
            # A Wwise loop may keep its event alive after the native exit.
            # Let the post-exit reverb decay before retiring this playing ID.
            if status.get('exits',0)>self._end_exits and status.get('segment_valid') is False:
                if self._tail_since is None:self._tail_since=now
            else:
                self._tail_since=None
            tail=0 if self._tail_since is None else now-self._tail_since
            quiet=tail>=2 and status.get('peak',1)<.001
            if now >= self._deadline or quiet or tail>=5:
                self.phase, self._deadline = 'fading', now + 6
                return 'fade', 300 if tail>=2 else None
            return None

        previous = self._last_status
        self._last_status = status.copy()
        bar = status.get('bars', 0) > previous.get('bars', 0)
        boundary = any(status.get(k, 0) > previous.get(k, 0) for k in ('entries', 'exits'))
        bar_seconds = min(4, max(1, (status.get('bar_ms') or 2000) / 1000))
        position = status.get('position_ms', 0)
        remaining = 0
        if status.get('segment_valid') and status.get('duration_ms', 0) > 0:
            remaining = (status['duration_ms'] - position) / 1000
            # Also recognize a position wrap if the callback counters stall.
            boundary |= previous.get('position_ms', 0) - position > 2000
        # Request native changes just ahead of a cue when possible.
        approaching = 0 < remaining <= bar_seconds and position > 2000
        if boundary:
            # Short intros, age transitions and paired exit/entry notifications
            # must not count as a complete main segment on a tour.
            if now - self._boundary_time >= 25:
                self._segments += 1
            self._boundary_time = now

        visit = self._visits[self._index]
        elapsed = now - self._since
        delta = elapsed - visit.seconds
        if self.style == 'tour':
            final_segment = self._segments == self._segment_goal - 1
            ready = self._segments >= self._segment_goal or (
                final_segment and approaching and now - self._boundary_time >= 25)
            # An absent segment clock still permits a full timed visit.
            if (self._segments or remaining > 0) and not ready:
                # Even a short tour can encounter a 100 s main section after
                # an intro and transition. Retain a cap for stalled positions.
                delta -= max(90, visit.seconds * .8)
        else:
            ready = (boundary or approaching) and delta >= -min(18, visit.seconds * .13)
        # Prefer the next musical boundary, then a bar, then a bounded fallback
        # for devices or events that never report synchronization callbacks.
        if ready or (delta >= 8 and bar) or delta >= 15:
            return self._advance(now, remaining)

        if self._rotated < len(visit.rotations) and delta < -12:
            due = visit.seconds * (self._rotated + 1) / (len(visit.rotations) + 1)
            late = elapsed - due
            # Prefer a segment exit to a bar. Don't interrupt a phrase just
            # because the nominal wall-clock time has arrived.
            short_age=visit.seconds<55
            if (late >= -min(10,due*.25) and (boundary or approaching)) or (
                short_age and late>=0 and (bar or late>=4)) or (
                late >= 10 and bar and status['bars'] % 4 == 0) or late >= 19:
                self.playlist = visit.rotations[self._rotated]
                self._rotated += 1
                self._last_change = now
                return 'playlist', self.playlist

        # Resolve the latest applicable cue, never replay a backlog of changes.
        # Leave space after a transition and between adjacent layer changes.
        for at, key in reversed(visit.layers):
            late = elapsed - at * visit.seconds
            if late < 0:
                continue
            if key != self.layer and now - self._last_change >= 6:
                phrase = bar and (status['bars'] % 4 == 0 or late >= bar_seconds)
                if phrase or boundary or approaching or late >= 2 * bar_seconds + 1:
                    self.layer, self._last_change = key, now
                    return 'layer', key
            break
        return None
