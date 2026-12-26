"""Silent Wwise transport test, isolated from the player's port, binary and logs."""
import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
from contextlib import contextmanager
from http.client import HTTPConnection
from pathlib import Path


ROOT = Path(__file__).resolve().parent
BUILD = ROOT / os.environ.get('IMPERIAL_OPUS_BUILD', 'build/v2')
PORT = 18767
CAT = json.loads((ROOT / 'audio_catalog.json').read_text(encoding='utf-8'))


def request(path, expected=200, **body):
    conn = HTTPConnection('127.0.0.1', PORT, timeout=3)
    try:
        if path == 'status':
            conn.request('GET', '/status')
        else:
            conn.request('POST', '/' + path, json.dumps(body), {'Content-Type': 'application/json'})
        response = conn.getresponse()
        result = json.loads(response.read())
        assert response.status == expected and result.get('ok', False) == (expected == 200), (path, response.status, result)
        return result
    finally:
        conn.close()


def wait_for(predicate, timeout=4):
    deadline = time.monotonic() + timeout
    while True:
        status = request('status')
        if predicate(status):
            return status
        if time.monotonic() > deadline:
            raise AssertionError(f'Timed out waiting for playback. Last status {status}')
        time.sleep(.08)


def parameter(name, value):
    request('rtpc', id=CAT['parameters'][name], value=value)


@contextmanager
def engine(exe, refills, log_path):
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', PORT))
    env = dict(os.environ, IMPERIAL_OPUS_PORT=str(PORT), IMPERIAL_OPUS_REFILLS=str(refills))
    with log_path.open('wb') as log:
        proc = subprocess.Popen([exe, ROOT / 'assets', '--desktop'], cwd=exe.parent,
                                env=env, stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            for _ in range(150):
                if proc.poll() is not None:
                    raise RuntimeError(f'Engine exited at startup, see {log_path}')
                try:
                    status = request('status')
                except ConnectionRefusedError:
                    time.sleep(.08)
                    continue
                assert status['refills'] == refills and not status['playing_id'], status
                break
            else:
                raise RuntimeError(f'No test listener, see {log_path}')
            # Silence at the emitter as well as both game RTPCs. Wait for the
            # 350 ms game-parameter ramp before posting a single music event.
            request('gain', value=0)
            parameter('mastervolume', 0)
            parameter('musicvolume', 0)
            time.sleep(.65)
            yield
        finally:
            proc.stdin.close()
            try:
                proc.wait(8)
            except subprocess.TimeoutExpired:
                proc.terminate()
                proc.wait(5)
                raise
        assert proc.returncode == 0, (proc.returncode, log_path)


def state(group, name):
    g = CAT['states'][group]
    request('state', group_id=g['id'], state_id=g['values'][name])


def opening(civ):
    request('stop')
    state('game_flow_states', 'Gameplay')
    state('game_mode', 'mp')
    switches = CAT['switches']['mus_civs']
    code = 'jpn' if civ == 'japanese' else civ[:3]
    sid = switches['values'][code]
    request('rtpc', id=switches['rtpc'], value=switches['inputs'][str(sid)])
    parameter('mus_playlist_select', 1)
    state('age_state', 'age_1')
    state('mus_layers_state', 'exp')
    parameter('music_combat_intensity', 0)
    event = CAT['civilizations'][civ]['play']
    playing = request('event', id=event, main=True)['playing_id']
    s = wait_for(lambda x: x['segment_valid'] and x['position_ms'] >= 150 and x['entries'] > 0)
    assert s['event_id'] == event and s['playing_id'] == playing and playing, (civ, s)
    assert not s['paused'] and not s['fading'], (civ, s)
    return s


def exercise(refills):
    started = time.monotonic()
    request('pause', expected=422)
    request('resume', expected=422)
    request('fade')  # EndOfEvent can beat a queued end-of-civilization fade.
    request('fade', expected=400, duration_ms=30001)
    request('event', expected=400, main='false', id=CAT['civilizations']['english']['play'])
    civs = sorted(CAT['civilizations'], key=lambda c: c == 'english')
    seen = set()
    for civ in civs:
        s = opening(civ)
        print(f'{refills} {civ}: id={s["playing_id"]}, segment={s["duration_ms"]} ms, '
              f'bar={s["bar_ms"]} ms, entries={s["entries"]}', flush=True)
        assert s['playing_id'] not in seen
        seen.add(s['playing_id'])
        if civ == 'jin':
            # Let a short segment finish naturally. The event stays active.
            boundary = wait_for(lambda x: x['entries'] > s['entries'] and x['exits'] > s['exits'],
                                s['duration_ms'] / 1000 + 8)
            assert boundary['playing_id'] == s['playing_id'] and boundary['bars'] > s['bars'], boundary
            print(f'{refills} natural exit {boundary["exits"]}, entries {boundary["entries"]}', flush=True)

    main_id = s['playing_id']
    s = wait_for(lambda x: x['bars'] > 0, 8)
    request('pause')
    request('pause')
    time.sleep(.4)
    a = request('status')
    time.sleep(.7)
    b = request('status')
    assert a['paused'] and b['paused'] and a['playing_id'] == b['playing_id'] == main_id, (a, b)
    assert a['position_ms'] > 0 and a['position_ms'] == b['position_ms'] and a['bars'] == b['bars'], (a, b)
    request('resume')
    c = wait_for(lambda x: not x['paused'] and x['position_ms'] >= b['position_ms'] + 250)
    assert c['playing_id'] == main_id, c
    request('resume')
    print(f'{refills} paused {a["position_ms"]} / {b["position_ms"]}, resumed {c["position_ms"]}', flush=True)

    # Other events must never replace the handle used for transport controls.
    for age in (2, 3, 4):
        event = CAT['events'][f'mus_shared_set_state_age{age}']['id']
        auxiliary = request('event', id=event)['playing_id']
        assert auxiliary and auxiliary != main_id
        time.sleep(.6)
        s = request('status')
        assert s['playing_id'] == main_id, s
    s = wait_for(lambda x: x['transitions'] > c['transitions'] and x['entries'] > c['entries'], 25)
    print(f'{refills} callbacks bars={s["bars"]}, entries={s["entries"]}, exits={s["exits"]}, '
          f'transitions={s["transitions"]}', flush=True)
    request('fade', duration_ms=650)
    fading = request('status')
    assert fading['playing_id'] == main_id and fading['fading'], fading
    ended = wait_for(lambda x: x['playing_id'] == 0)
    assert not ended['paused'] and not ended['fading']
    opening('english')
    request('stop')
    stopped = request('status')
    assert stopped['playing_id'] == stopped['bars'] == stopped['entries'] == 0
    return dict(refills=refills, civs=len(seen), seconds=round(time.monotonic() - started, 2),
                paused_ms=a['position_ms'], resumed_ms=c['position_ms'],
                natural_exits=boundary['exits'], fade_ended=not ended['playing_id'],
                **{k: s[k] for k in ('bars', 'entries', 'exits', 'transitions')},
                **{k: stopped[k] for k in ('voice_starvations', 'source_starvations', 'dropped_logs')})


def main():
    logs = ROOT / 'build' / 'log'
    logs.mkdir(parents=True, exist_ok=True)
    results = []
    with tempfile.TemporaryDirectory(prefix='transport-', dir=logs) as temp:
        exe = Path(temp) / 'wwise_wrapper.exe'
        shutil.copy2(BUILD / 'Release' / exe.name, exe)
        for refills in (4, 6):
            log_path = logs / f'transport-{refills}.log'
            with engine(exe, refills, log_path):
                result = exercise(refills)
            print('PASS', result, flush=True)
            results.append(result)
    (logs / 'transport.json').write_text(json.dumps(results, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
