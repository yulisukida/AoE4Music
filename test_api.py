"""Check loopback transport and rejection paths without a sound engine."""
import os,subprocess,json,time,socket
from http.client import HTTPConnection
from pathlib import Path
from test_ignition import run

def request(path,data,headers=None):
    conn=HTTPConnection('127.0.0.1',int(os.environ['IMPERIAL_OPUS_PORT']),timeout=3)
    try:
        conn.request('POST','/'+path,data,headers or {})
        r=conn.getresponse()
        return r.status,r.read()
    finally:
        conn.close()

def main():
    os.environ.setdefault('IMPERIAL_OPUS_PORT', '18766')
    with socket.socket() as s:
        s.bind(('127.0.0.1',int(os.environ['IMPERIAL_OPUS_PORT'])))
    exe=Path(__file__).parent/os.environ.get('IMPERIAL_OPUS_BUILD','build/v2')/'Release/api_test.exe'
    p=subprocess.Popen([exe],stdout=subprocess.PIPE,text=True)
    try:
        for _ in range(50):
            assert p.poll() is None
            try:
                assert request('event','{')[0]==400
                break
            except ConnectionRefusedError:
                time.sleep(.05)
        else:
            raise RuntimeError('No listener')
        for key in ['null','-1','4294967296','0','1.2','"1"','true']:
            assert request('event','{"id":'+key+'}')[0]==400
        assert request('stop','{}',{'Origin':'http://localhost'})[0]==403
        assert request('state','{}')[0]==400
        assert request('rtpc','{}')[0]==400
        delays=[]
        commands=[]
        def check(path,**kw):
            status,body=request(path,json.dumps(kw))
            assert status==422 and json.loads(body)['ok'] is False
            commands.append((path,kw))
        catalog=json.loads(Path(__file__).with_name('audio_catalog.json').read_text(encoding='utf8'))
        civ=catalog['switches']['mus_civs']
        check('switch',group_id=civ['id'],switch_id=civ['values']['eng'])
        run(send=check,wait=delays.append)
        assert delays==[10,25]
        assert [k for k,_ in commands]==['switch','state','state','state','rtpc','event','state','rtpc','stop']
        lines=p.communicate(timeout=4)[0].splitlines()
        assert len(lines)==len(commands) and p.returncode==0
        for (name,data),line in zip(commands,lines):
            op,first,second,value=line.split()
            assert int(op)==['event','state','rtpc','stop','switch'].index(name)
            assert int(first)==data.get('id',data.get('group_id',0))
            assert int(second)==data.get('state_id',data.get('switch_id',0))
            assert float(value)==data.get('value',0)
        print('PASS: HTTP validation, engine rejection, command order and unsigned IDs. No audio.')
    finally:
        if p.poll() is None:
            p.terminate()
            p.wait()

if __name__=='__main__':
    main()
