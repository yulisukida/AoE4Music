"""Cross-check the v150 high-quality event, switch, playlist, transition and media graphs."""
import hashlib, json, struct
from inspect_music import assets, root, hirc, u, ET
from companion import CIVS, CAT, EVENTS, LAYERS
if not __debug__: raise RuntimeError('Run without -O')
d = assets / 'audiohigh'
o = hirc(d / 'card_structures_00.bnk')
ev = hirc(d / 'card_events_00.bnk')
tr = json.loads((root / 'tracks_audiohigh.json').read_text(encoding='utf8'))
states = CAT['states']
ages = states['age_state']
loops = states['mus_loop_end_state']
pl = CAT['switches']['mus_playlist_switch']
st = CAT['switches']['mus_stingers']
civs = CAT['switches']['mus_civs']

def P(i): return struct.pack('<I', i)
def actions(name):
    b = ev[4, EVENTS[name]['id']]
    assert len(b) == 1 + 4 * b[0]
    return [ev[3, u(b, j)] for j in range(1, len(b), 4)]
def targets(name, opcode):
    return [u(a, 2) for a in actions(name) if a[:2].hex() == opcode]
def tree(v, g):
    b = o[12, v]
    j = b.rindex(P(g['id']))
    assert j + 10 + u(b, j+5) == len(b) and b[j+4] == int(g is not pl)
    assert j + 22 + 12 * struct.unpack_from('<H', b, j+16)[0] == len(b)
    t = {u(b, i): u(b, i+4) for i in range(j+22, len(b), 12)}
    assert set(t) <= set(g['values'].values()) | {0}
    return t
def switches(v, g):
    b = o[6, v]; j = b.index(P(g['id']))
    k = j + 13 + 4 * u(b, j+9); n = u(b, k); k += 4; t = {}
    for _ in range(n):
        key, N = struct.unpack_from('<II', b, k); k += 8
        t[key] = [u(b, k+4*i) for i in range(N)]; k += 4 * N
    return t
def kids(kind, v, child):
    b = o[kind, v]
    for j in range(20, len(b)-4):
        n = u(b, j)
        if not 0 < n < 100 or j + 4 + 4 * n > len(b): continue
        vs = struct.unpack_from('<%dI' % n, b, j+4)
        if all((child, i) in o and P(v) in o[child, i] for i in vs): return vs
    raise ValueError((kind, v))

manifest = {s[66:]: s[:64] for s in (root / 'manifest.sha256').read_text().splitlines()}
verified = set()
def verify(path):
    p = assets / path
    if path not in verified:
        with p.open('rb') as f:
            assert hashlib.file_digest(f, 'sha256').hexdigest() == manifest['assets/' + path], path
        verified.add(path)

for f in ['audiohigh/Init.bnk', 'audiohigh/card_structures_00.bnk', 'audiohigh/card_events_00.bnk', 'audio/card_streaming_00.bnk']:
    verify(f)
for x in tr.values():
    if 'Music_Core' in x['name']:
        verify(x.get('path', x.get('bank')))

xml = ET.parse(d / 'SoundbanksInfo.xml')
bus = {int(x.get('Id')): x.get('Name') for x in xml.iter('Bus') if P(states['mus_layers_state']['id']) in o[8, int(x.get('Id'))]}
layers = states['mus_layers_state']['values']
audible = {}
for bid, name in bus.items():
    b = o[8, bid]; j = b.index(P(states['mus_layers_state']['id']))
    gains = {}
    for i in range(j+6, j+6+12*b[j+5], 12):
        assert b[i+4:i+8] == bytes.fromhex('01000400')
        gains[u(b, i)] = struct.unpack_from('<f', b, i+8)[0]
    audible[name] = {n for n in LAYERS if gains.get(layers[n], 0) > -96}

def segment_info(segs, container_id):
    tracks = {i for s in segs for i in kids(10, s, 11)}
    media = set(); routes = set()
    for i in tracks:
        b = o[11, i]
        for j in range(5, 5+14*u(b, 1), 14):
            mid = u(b, j+5); assert i in tr[str(mid)]['track_ids']
            media.add(mid)
            if tr[str(mid)]['name'].lower().endswith('_exp.wav') and not any(P(q) in b for q in bus):
                routes.add('Exp_Bus')
        routes.update(name for q, name in bus.items() if P(q) in b)
    assert media
    return dict(container=container_id, segments=len(segs), tracks=len(tracks), media=sorted(media),
                layers=sorted(set.union(*(audible[n] for n in routes))))

def playlist(v):
    p = tree(v, loops)[loops['values']['mus_loop_state']]
    return segment_info(kids(13, p, 10), p)

def native_transitions(rid, branches):
    b = o[12, rid]
    idx = b.index(b'\x01\x00\x00\x00\xff\xff\xff\xff')
    num_rules = u(b, idx - 4)
    p = idx
    rules = []
    for _ in range(num_rules):
        ns = u(b, p); p += 4
        srcs = [u(b, p+4*k) for k in range(ns)]; p += 4 * ns
        nd = u(b, p); p += 4
        dsts = [u(b, p+4*k) for k in range(nd)]; p += 4 * nd
        p += 21 + 26
        has_tr = b[p]; p += 1
        tr_seg = None
        if has_tr:
            tr_seg = u(b, p); p += 4 + 12 + 12 + 2
        if tr_seg:
            rules.append((set(srcs), set(dsts), tr_seg))
    out = {}
    for a in range(1, 4):
        src_node = branches[ages['values'][f'age_{a}']]
        dst_node = branches[ages['values'][f'age_{a+1}']]
        if src_node == dst_node:
            out[a] = None
            continue
        seg = next((tr_seg for s, dset, tr_seg in rules if src_node in s and dst_node in dset), None)
        out[a] = segment_info([seg], seg) if seg else None
    return out

def main():
    empty = [n for n in EVENTS if not actions(n)]
    report = {}
    for civ, (cn, code) in CIVS.items():
        rid, = targets('mus_core_event_play_' + civ, '0304')
        branches = tree(rid, ages)
        report[civ] = {}
        for a in range(1, 5):
            age = 'age_' + str(a); sid = ages['values'][age]
            name = 'mus_shared_set_state_age' + str(a)
            assert any(x.endswith(P(ages['id']) + P(sid)) for x in actions(name))
            lists = {str(int(pl['inputs'][str(key)])): playlist(v) for key, v in tree(branches[sid], pl).items()}
            assert lists and '1' in lists
            trans = ages['values'].get(f'age_{a}_{a+1}')
            transition = playlist(branches[trans]) if trans in branches else None
            report[civ][str(a)] = dict(lists=lists, transition=transition)
        print(civ, [(len(x['lists']), bool(x['transition'])) for x in report[civ].values()])
    gaps = {n: [c for c, v in CAT['civilizations'].items() if v['stop'] not in targets(n, '0321')]
            for n in EVENTS if n.startswith('mus_core_event_stop_all_civs')}
    data = dict(civs=report, empty=empty, verified_files=len(verified), stop_gaps=gaps)
    (root / 'availability.json').write_text(json.dumps(data, indent=2), encoding='utf8')
    print(len(verified), 'files checked')

if __name__ == '__main__':
    main()
