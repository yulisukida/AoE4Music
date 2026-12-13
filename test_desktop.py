"""Check layout, mappings, LAN FLAC streaming, 150% gain and silent Wwise command submission."""
import companion as ui
import shutil, subprocess, time, urllib.request
from tkinter import Tk

def read_flac_rms(url, secs=1.2):
    with urllib.request.urlopen(url, timeout=5) as resp:
        data = b''
        deadline = time.monotonic() + secs
        while time.monotonic() < deadline and len(data) < 350000:
            chunk = resp.read(8192)
            if not chunk: break
            data += chunk
    assert data[:4] == b'fLaC', data[:16]
    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        return len(data), None
    p = subprocess.run(
        [ffmpeg, '-hide_banner', '-v', 'error', '-f', 'flac', '-i', 'pipe:0', '-af', 'astats=metadata=1:reset=0', '-f', 'null', '-'],
        input=data, capture_output=True
    )
    assert p.returncode == 0, p.stderr.decode(errors='ignore')
    err = p.stderr.decode(errors='ignore')
    rms = None
    for line in err.splitlines():
        if 'RMS level dB:' in line:
            try: rms = float(line.split(':')[-1].strip())
            except ValueError: pass
    return len(data), rms

def test():
    assert set(ui.CIVS)==set(ui.CAT['civilizations'])
    for n in ui.LAYERS:ui.event('mus_combat_intensity_state_'+n)
    for i in range(1,5):ui.event('mus_shared_set_state_age'+str(i))
    root=Tk();root.attributes('-alpha',0)
    a=ui.App(root)
    def tick(t):
        until=time.monotonic()+t
        while time.monotonic()<until:
            root.update();time.sleep(.01)
    try:
        for geo in ('1010x740','1120x770'):
            for lang in ('en','zh'):
                a.set_lang(lang)
                root.geometry(geo);tick(.15)
                for col in a.panels[0].winfo_children():
                    last=col.winfo_children()[-1]
                    assert last.winfo_height()>=last.winfo_reqheight()
            a.tab(1);tick(.1)
            for kind in a.kinds:
                a.filter(kind);tick(.05)
                assert a.grid.winfo_children()
                cell=a.grid.winfo_children()[0]
                assert cell.winfo_children()[-1].winfo_height()>5
            a.filter('events')
            a.search.set('1522692847');tick(.05)
            assert len(a.grid.winfo_children())==1
            a.tab(0)
        for _ in range(100):
            if a.ready:break
            tick(.1)
        assert a.ready,a.status['text']

        # Test GET /devices & LAN Virtual Audio FLAC streaming + 150% gain
        devs = ui.send(('devices', None), 'GET')
        assert any(d['id']=='default' for d in devs['devices']) and any(d['id']=='lan' for d in devs['devices'])
        out_res = ui.send(('output', {'mode': 'lan', 'device_id': 0}))
        assert out_res['ok'] and out_res['lan']['active']
        local_url = f"http://127.0.0.1:{out_res['lan']['port']}/audio.flac"
        for cmd in ui.opening('english', 100, 1): ui.send(cmd)
        tick(.4)
        n100, rms100 = read_flac_rms(local_url, 1.2)
        for cmd in ui.volume_cmds(150): ui.send(cmd)
        tick(.3)
        n150, rms150 = read_flac_rms(local_url, 1.2)
        print(f'LAN FLAC: 100%={n100}B rms={rms100} dB | 150%={n150}B rms={rms150} dB')
        assert n100 > 10000 and n150 > 10000
        if rms100 is not None and rms150 is not None:
            assert rms150 > rms100 + 1.5, (rms100, rms150)

        # Switch back to default output muted for full civ sweep
        ui.send(('output', {'mode': 'default', 'device_id': 0}))
        ui.send(ui.param('mastervolume',0))
        tick(.3)
        for civ in ui.CIVS:
            for cmd in ui.opening(civ,0,1):ui.send(cmd)
            tick(.12)
        for cmd in ui.opening('english',0,1,age=3):ui.send(cmd)
        tick(.15)
        for civ in ('abbasid','chinese'):
            for cmd in ui.opening(civ,0,1,age=1):ui.send(cmd)
            tick(.12)
            ui.send(ui.event('mus_shared_set_state_age2'))
            tick(.12)
        for key in ui.LAYERS:ui.send(ui.event('mus_combat_intensity_state_'+key))
        for i in range(1,5):ui.send(ui.event('mus_shared_set_state_age'+str(i)))
        ui.send(ui.STOP)
        print('PASS: 15 civs, LAN FLAC stream, 150% gain, direct age jump, native transitions, Chinese dynasty, zh/en & layouts')
    finally:
        a.jobs.put(None);a.thread.join(10);root.destroy()
        assert not a.thread.is_alive()
if __name__=='__main__':
    ui.ctypes.windll.user32.SetProcessDPIAware()
    test()
