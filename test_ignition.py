"""Run against the real wrapper. HTTP success alone cannot certify audible output."""
from pathlib import Path
from http.client import HTTPConnection
import json, time, argparse

def post(endpoint, **payload):
    conn = HTTPConnection('127.0.0.1',8765,timeout=5)
    try:
        conn.request('POST','/'+endpoint,json.dumps(payload,allow_nan=False),
                     {'Content-Type':'application/json'})
        response=conn.getresponse()
        result=json.loads(response.read())
        print(f'{time.monotonic():.3f}', endpoint,payload,result,flush=True)
        if response.status!=200 or result.get('ok') is not True:
            raise RuntimeError(result)
        if endpoint=='event' and not result.get('playing_id'):
            raise RuntimeError('Missing Wwise playing ID')
    finally:
        conn.close()

def run(combat=4100.0, hold=25, send=post, wait=time.sleep):
    m=json.loads(Path(__file__).with_name('music_map.json').read_text(encoding='utf8'))
    def state(group,name):
        g=m['state_groups'][group]
        send('state',group_id=g['id'],state_id=g['states'][name])
    def intensity(value):
        send('rtpc',id=m['rtpc']['id'],value=value)
    catalog=json.loads(Path(__file__).with_name('audio_catalog.json').read_text(encoding='utf8'))
    flow=catalog['states']['game_flow_states']
    send('state',group_id=flow['id'],state_id=flow['values']['Gameplay'])
    state('age_state','age_1')
    state('mus_layers_state','exp')
    intensity(0.0)
    try:
        send('event',id=m['play_event_id'])
        wait(10)
        state('mus_layers_state','tens_comb')
        intensity(combat)
        wait(hold)
    finally:
        send('stop')

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--combat',type=float,default=4100.0,help='test point from bank curves, not a game threshold')
    p.add_argument('--hold',type=int,default=25)
    a=p.parse_args()
    run(a.combat,a.hold)
