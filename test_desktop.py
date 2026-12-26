"""Exercise the desktop with a separate engine and a loopback-only FLAC stream."""
import math
import os
import shutil
import socket
import subprocess
import struct
import time
from http.client import HTTPConnection
from pathlib import Path
from tkinter import Tk
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
DATA = ROOT / 'build' / 'desktop-test'
PORT = 18768


def read_flac_rms(port):
    # Collect complete frames, including constant (silent) subframes. Reading
    # arbitrary chunks could truncate the last frame or hang on long silence.
    data = bytearray()
    energy = [0, 0]
    frames = 64
    conn = HTTPConnection('127.0.0.1', port, timeout=4)
    try:
        conn.request('GET', '/audio.flac')
        resp = conn.getresponse()
        assert resp.status == 200 and resp.getheader('Content-Type') == 'audio/flac'

        def read(size):
            part = resp.read(size)
            assert len(part) == size, 'Truncated FLAC stream'
            data.extend(part)
            return part

        header = read(42)
        assert header[:8] == b'fLaC\x80\x00\x00\x22', header[:8]
        info = int.from_bytes(header[18:26], 'big')
        audio_format = (info >> 44, ((info >> 41) & 7) + 1, ((info >> 36) & 31) + 1)
        assert audio_format == (48000, 2, 24), audio_format
        for index in range(frames):
            # This encoder sends fixed blocks of 1024 independent stereo samples.
            frame = read(6)
            assert frame[:4] == b'\xff\xf8\xaa\x1c' and frame[4] == index, frame
            for channel in (0, 1):
                kind = read(1)[0]
                assert kind in (0, 2), kind
                raw = read(3 if kind == 0 else 3072)
                total = sum(int.from_bytes(raw[i:i+3], 'big', signed=True)**2
                            for i in range(0, len(raw), 3))
                energy[channel] += total * (1024 if kind == 0 else 1)
            read(2)  # frame CRC
    finally:
        conn.close()
    assert all(energy), f'Silent FLAC channel: {energy}'
    if ffmpeg := shutil.which('ffmpeg'):
        decoded = subprocess.run(
            [ffmpeg, '-v', 'error', '-xerror', '-f', 'flac', '-i', 'pipe:0', '-f', 's24le', 'pipe:1'],
            input=data, capture_output=True, timeout=10)
        assert decoded.returncode == 0, decoded.stderr.decode(errors='replace')
        assert len(decoded.stdout) == frames * 1024 * 6 and any(decoded.stdout)
    rms = 10 * math.log10(sum(energy) / (frames * 1024 * 2 * (1 << 46)))
    return len(data), round(rms, 2)


def test():
    settings = dict(IMPERIAL_OPUS_PORT=str(PORT), IMPERIAL_OPUS_DATA=str(DATA),
                    IMPERIAL_OPUS_BUILD='build/v2', IMPERIAL_OPUS_LAN_LOCAL_ONLY='1')
    with patch.dict(os.environ, settings):
        import companion as ui
        DATA.mkdir(parents=True, exist_ok=True)
        # The test may share a Python interpreter with other tests importing companion.
        with patch.multiple(ui, PORT=PORT, DATA_DIR=DATA, BUILD_DIR=Path('build/v2'),
                            CONFIG_PATH=DATA/'config.json', LOG_PATH=DATA/'player.log'):
            exe = ui.find_wrapper_exe()
            if exe.resolve() != ROOT / 'build/v2/Release/wwise_wrapper.exe' or \
                    b'IMPERIAL_OPUS_LAN_LOCAL_ONLY' not in exe.read_bytes():
                raise RuntimeError('Rebuild build/v2 with loopback-only streaming before testing')
            with socket.socket() as probe:
                probe.bind(('127.0.0.1', PORT))
            ui.ctypes.windll.user32.SetProcessDPIAware()
            exercise(ui)


def exercise(ui):
    assert set(ui.CIVS)==set(ui.CAT['civilizations'])
    for n in ui.LAYERS:ui.event('mus_combat_intensity_state_'+n)
    for i in range(1,5):ui.event('mus_shared_set_state_age'+str(i))
    root=Tk();root.attributes('-alpha',0)
    errors=[]
    root.report_callback_exception=lambda *exc:errors.append(exc)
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
                for col in a.panels[0].pack_slaves():
                    last=col.pack_slaves()[-1]
                    assert last.winfo_height()>=last.winfo_reqheight(), (geo,lang,last)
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
        for _ in range(260):
            if a.ready:break
            tick(.1)
        assert a.ready,a.status['text']
        assert not errors,errors

        def mute_and_stop():
            ui.send(('gain', {'value': 0}))
            ui.send(ui.param('mastervolume', 0))
            ui.send(ui.param('musicvolume', 0))
            ui.send(ui.STOP)
            tick(.65)
            assert not ui.send(('status', None), 'GET')['playing_id']

        mute_and_stop()
        devs = ui.send(('devices', None), 'GET')
        assert any(d['id']=='default' for d in devs['devices']) and any(d['id']=='lan' for d in devs['devices'])
        out_res = ui.send(('output', {'mode': 'lan', 'device_id': 0}))
        lan = out_res['lan']
        status = ui.send(('status', None), 'GET')
        if not (lan['active'] and lan['ip'] == '127.0.0.1' and status['output'] == 'lan'
                and status['capture_ready'] and not status['fallback']):
            raise RuntimeError(f'Isolated capture not active: {out_res}')
        ui.send(ui.param('mastervolume', 100))
        a.combos[0].current(3);a.option_changed(0)
        a.auto_btn.invoke()
        tick(1.2)
        status=ui.send(('status',None),'GET')
        assert a.program and a.rotate.get() and a.snapshot.get('playing_id')==status['playing_id']!=0
        assert status['segment_valid'] and status['bars'] and status['peak']>0,status
        a.pause_btn.invoke();tick(.55)
        frozen=ui.send(('status',None),'GET')
        tick(.55)
        assert frozen['paused'] and a.paused and a.snapshot['position_ms']==frozen['position_ms']
        a.pause_btn.invoke();tick(.7)
        assert not a.paused and a.snapshot['position_ms']>frozen['position_ms']
        a.hold_btn.invoke()
        frozen_clock=a.elapsed
        tick(.6)
        assert a.elapsed==frozen_clock and a.held and not a.paused
        a.hold_btn.invoke()
        a.toggle_record();tick(1.15)
        assert a.recording.get('active') and str(a.out_combo['state'])=='disabled'
        a.toggle_record();tick(.5)
        rec=a.recording
        assert not rec['active'] and not rec['error'] and not rec['dropped_frames'],rec
        wav=DATA/'Recordings'/rec['file']
        decoded=wav.read_bytes()
        assert decoded[:4]==b'RIFF' and decoded[8:12]==b'WAVE'
        assert struct.unpack_from('<HI',decoded,22)==(2,48000)
        assert struct.unpack_from('<H',decoded,34)[0]==32 and rec['frames']>20000
        assert max(map(abs,memoryview(decoded)[80:].cast('f')))>0.001
        print('PASS: real pause/resume, hold, WAV capture',rec['frames'],'frames')
        if a.encoder:
            a.save_flac()
            for _ in range(80):
                if not a.exporting:break
                tick(.1)
            flac=wav.with_suffix('.flac')
            assert a.exported==rec['file'] and flac.exists(),a.last_status
            b=flac.read_bytes()
            info=int.from_bytes(b[18:26],'big')
            assert b[:4]==b'fLaC' and info>>44==48000 and (info>>36 & 31)+1==24
            assert info & ((1<<36)-1)==rec['frames']
            flac.unlink()
            print('PASS: 24-bit FLAC export, sample count matches WAV')
        wav.unlink()  # File created by this test in its own data directory.
        expected=a.order[1]
        a.next_civ.invoke();tick(.8)
        assert a.civ==expected and a.program and a.snapshot['playing_id']!=status['playing_id']
        current=a.snapshot['playing_id']
        a.layers[2].invoke();tick(.3)
        assert a.program and a.random_locked and a.mode=='exp'
        a.auto_btn.invoke();tick(.4)
        assert not a.program and a.playing and a.snapshot['playing_id']==current!=0
        assert a.snapshot['position_ms']>0
        print('PASS: shuffle lock and uninterrupted manual takeover, playing ID',current)
        a.layers[2].invoke();tick(.3)
        assert not a.program and a.mode=='tens_comb' and a.playing
        a.stop();tick(.4)
        for cmd in ui.opening('english', 100, 1): ui.send(cmd)
        tick(1)
        n100, rms100 = read_flac_rms(lan['port'])
        gain_cmds = ui.volume_cmds(150)
        assert ('gain', {'value': 1.5}) in gain_cmds
        for cmd in gain_cmds: ui.send(cmd)
        tick(.45)
        n150, rms150 = read_flac_rms(lan['port'])
        print(f'LAN FLAC: 100%={n100}B rms={rms100} dB | 150%={n150}B rms={rms150} dB')
        # Different passages can have different loudness at identical gain.
        # Verify both signals and the gain command independently.
        lan = ui.send(('devices', None), 'GET')['lan']
        assert lan['frames'] >= 2 * 64 * 1024 and not lan['dropped_blocks'], lan

        # Keep all tests on the silent sink, including civilization switches.
        mute_and_stop()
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
        mute_and_stop()
        restored=ui.send(('output', {'mode': 'default', 'device_id': 0}))
        assert restored['current']=='default' and not restored['lan']['active'],restored
        assert not errors,errors
        print('PASS: 15 civs, 24-bit/48-kHz stereo FLAC, gain commands, age jumps, transitions, zh/en layouts')
    finally:
        a.jobs.put(None);a.thread.join(10);root.destroy()
        assert not a.thread.is_alive()
if __name__=='__main__':
    test()
