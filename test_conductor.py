"""Deterministic fake-clock tests. No Tk, network, audio or Wwise required."""
import json
from pathlib import Path
import random
import unittest

from conductor import Conductor


AUDIT = json.loads(Path(__file__).with_name('availability.json').read_text(encoding='utf8'))
PLAYING = {'ok': True, 'playing_id': 41}
STOPPED = {'ok': True, 'playing_id': 0}


def snapshot(t, segment=64):
    return dict(PLAYING, bars=t // 2, bar_ms=2000, entries=t // segment + 1,
                exits=t // segment, position_ms=t % segment * 1000,
                duration_ms=segment * 1000, segment_valid=True)


class TestConductor(unittest.TestCase):
    def run_program(self, civ, style, length='standard', clock=snapshot):
        player = Conductor(AUDIT, civ, style, length, rng=random.Random(137))
        ages = AUDIT['civs'][civ]
        def current():
            return ages[str(player.age)]['lists'][str(player.playlist)]
        containers = [current()['container']]
        actions = []
        for t in range(player.target_seconds * 3 + 120):
            status = STOPPED if player.phase == 'outro' else clock(t)
            action = player.tick(status, t)
            if action is None:
                continue
            name, value = action
            actions.append(action)
            if name == 'upgrade' or name == 'playlist':
                self.assertEqual(value, player.age if name == 'upgrade' else player.playlist)
                if name == 'upgrade':
                    self.assertIn(str(player.playlist), ages[str(player.age-1)]['lists'])
                containers.append(current()['container'])
            elif name == 'layer':
                self.assertIn(value, current()['layers'])
            elif name == 'next':
                break
        self.assertEqual([v for k, v in actions if k == 'upgrade'], [2, 3, 4])
        self.assertEqual(actions[-2:], [('outro', None), ('next', None)])
        self.assertEqual(player.phase, 'done')
        self.assertIsNone(player.tick(STOPPED, t+1))
        if style == 'tour':
            unique = {v['container'] for a in ages.values() for v in a['lists'].values()}
            self.assertCountEqual(containers, unique)
        return [v for k, v in actions if k == 'layer']

    def test_all_civilizations_and_lengths(self):
        for civ in AUDIT['civs']:
            for length in ('short', 'standard', 'long'):
                with self.subTest(civ=civ, length=length):
                    self.run_program(civ, 'tour', length)
                    layers = self.run_program(civ, 'symphony', length)
                    self.assertIn('tens_comb_rare', layers)
                    self.assertEqual(layers[-1], 'exp')

    def test_style_contrasts(self):
        peace = self.run_program('chinese', 'peace')
        war = self.run_program('chinese', 'war')
        game = self.run_program('chinese', 'simulation')
        self.assertEqual(set(peace), {'exp', 'tens'})
        self.assertGreater(war.count('tens_comb_rare'), 4)
        self.assertIn('tens_comb', game)
        self.assertNotEqual(war, game)
        self.assertEqual(game, self.run_program('chinese', 'simulation'))

    def test_missing_callbacks(self):
        for style in ('symphony', 'peace', 'war', 'simulation', 'tour'):
            self.run_program('mongols', style, 'short', clock=lambda t: PLAYING)

    def test_random_playlists_within_age(self):
        first_lists = set()
        for civ, ages in AUDIT['civs'].items():
            for seed in range(4):
                p = Conductor(AUDIT, civ, 'simulation', rng=random.Random(seed))
                seen = set()
                first_lists.add(p.playlist)
                rotated = set()
                for t in range(1500):
                    action = p.tick(snapshot(t), t)
                    if t == 0 or action and action[0] in ('upgrade','playlist'):
                        loop = ages[str(p.age)]['lists'][str(p.playlist)]['container']
                        self.assertNotIn(loop, seen, (civ,p.age,p.playlist))
                        seen.add(loop)
                        if action and action[0]=='playlist':rotated.add(p.age)
                for age, spec in ages.items():
                    if len({v['container'] for v in spec['lists'].values()}) > 1:
                        self.assertIn(int(age),rotated,(civ,age))
        self.assertGreater(len(first_lists),1)
        p=Conductor(AUDIT,'english','simulation',rotate=False)
        self.assertFalse(any((p.tick(snapshot(t),t) or ('',))[0]=='playlist' for t in range(1400)))

    def test_bar_and_segment_synchronization(self):
        player = Conductor(AUDIT, 'english', length='short')
        self.assertIsNone(player.tick(snapshot(20), 20))
        self.assertIsNone(player.tick(snapshot(21), 21))
        self.assertEqual(player.tick(snapshot(24), 24), ('layer', 'tens'))
        self.assertEqual(player.tick(snapshot(32), 32), ('layer', 'exp'))
        self.assertIsNone(player.tick(snapshot(35), 35))
        self.assertEqual(player.tick(snapshot(36, 38), 36), ('upgrade', 2))
        self.assertIsNone(player.tick(snapshot(36, 38), 36))

    def test_later_age_weight_and_post_exit_silence(self):
        player=Conductor(AUDIT,'scots')
        self.assertEqual([round(v.seconds) for v in player._visits],[114,228,342,456])
        for t in range(1300):
            if player.tick(snapshot(t),t)==('outro',None):break
        self.assertEqual(player.phase,'outro')
        silence=dict(PLAYING,exits=999,segment_valid=False,peak=0.)
        self.assertIsNone(player.tick(silence,t+16))
        self.assertEqual(player.tick(silence,t+18),('fade',300))
        self.assertEqual(player.tick(STOPPED,t+19),('next',None))

    def test_tour_skips_intro_and_honors_long_segments(self):
        player = Conductor(AUDIT, 'english', 'tour', 'short')
        for t in range(109):
            status = snapshot(t, 10) if t < 10 else snapshot(t-10, 100)
            if t >= 10:
                status['entries'] += 1
                status['exits'] += 1
            result = player.tick(status, t)
            if t < 108:
                self.assertEqual(player.playlist, 1)
        self.assertEqual(result, ('playlist', 2))

    def test_tour_budgets_and_hold_resync(self):
        for civ in AUDIT['civs']:
            p=Conductor(AUDIT,civ,'tour')
            self.assertEqual([sum(v.seconds//60 for v in p._visits if v.age==age)
                              for age in range(1,5)],[7,14,21,28])
        p=Conductor(AUDIT,'english','tour','short')
        p.tick(snapshot(0),0)
        p.tick(snapshot(28),28)
        p.resync(snapshot(148),28)
        self.assertIsNone(p.tick(snapshot(149),29))
        self.assertEqual(p.playlist,1)

    def test_pause_and_missing_end_callback(self):
        player = Conductor(AUDIT, 'viking', length='short')
        self.assertIsNone(player.tick(STOPPED, 0))
        self.assertIsNone(player.tick(PLAYING, 0))
        for _ in range(50):
            self.assertIsNone(player.tick(dict(PLAYING, paused=True), 50))
        self.assertEqual(player.tick(PLAYING, 26), ('layer', 'tens'))
        for t in range(27, 500):
            if player.tick(PLAYING, t) == ('outro', None):
                break
        self.assertEqual(player.phase, 'outro')
        self.assertIsNone(player.tick(PLAYING, t+30))
        self.assertEqual(player.tick(PLAYING, t+45), ('fade', None))
        self.assertIsNone(player.tick(dict(PLAYING, fading=True), t+46))
        self.assertEqual(player.tick(PLAYING, t+51), ('next', None))
        self.assertIsNone(player.tick(STOPPED, t+52))

    def test_no_audio_and_unexpected_end(self):
        player = Conductor(AUDIT, 'scots')
        self.assertIsNone(player.tick(STOPPED, 7))
        self.assertEqual(player.tick(STOPPED, 8), ('next', None))
        player = Conductor(AUDIT, 'scots')
        self.assertIsNone(player.tick(PLAYING, 1))
        self.assertEqual(player.tick(STOPPED, 2), ('next', None))


if __name__ == '__main__':
    unittest.main()
