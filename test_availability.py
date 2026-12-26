"""Exercise the actual Tk button callbacks without touching a running audio session."""
import companion as ui
from unittest.mock import patch

def run():
    assert not hasattr(ui, 'HOT')
    assert not hasattr(ui, 'WONDER')
    assert not hasattr(ui, 'TRANS')
    assert all(e[0] in ui.KINDS for e in ui.INDEX)
    assert not any('stinger' in e[3] or 'sting' in e[3] or 'wonder_trans' in e[3] or e[3] in ('age_state / age_1_2','age_state / age_2_3','age_state / age_3_4') for e in ui.INDEX)
    assert ui.volume_cmds(70)==[ui.param('musicvolume',70),('gain',{'value':1.0})]
    assert ui.volume_cmds(150)==[ui.param('musicvolume',100),('gain',{'value':1.5})]

    ui.ctypes.windll.user32.SetProcessDPIAware()
    r=ui.tk.Tk();r.attributes('-alpha',0)
    errors=[]
    r.report_callback_exception=lambda *args:errors.append(args)
    with patch.object(ui.threading.Thread,'start'):
        a=ui.App(r)
    assert not hasattr(a, 'quick')
    assert not hasattr(a, 'dynasty_btn')
    r.geometry('1010x700');r.update()
    a.ready=True
    history=[]
    def record(label,*commands):
        history.extend(commands)
        return True
    a.submit=record
    def enabled(b):
        on=b['state']=='normal'
        assert ('NA' in b['text']) != on
        return on
    tested=0
    for civ in ui.CIVS:
        a.choose(civ)
        assert a.age==1
        a.startbtn.invoke()
        assert ui.event('mus_core_event_play_'+civ) in history
        for age,n in enumerate([7,5,4,4],1):
            a.ages[age-1].invoke()
            assert ui.STOP in history[-11:]
            assert ui.state('age_state',f'age_{age}') in history[-11:]
            assert history[-1]==ui.event('mus_core_event_play_'+civ)
            assert a.age==age and a.playing
            assert enabled(a.upgrade_btn)==(age<4)
            for j,b in enumerate(a.plbuttons,1):
                assert enabled(b)==(j<=n)
                count=len(history);b.invoke()
                if j>n:
                    assert len(history)==count
                else:
                    assert a.pl==j
                    assert all(enabled(w) for w in a.layers)
                    tested+=1
            bad=[e for e in ui.INDEX if e[3].startswith('mus_playlist_switch / ') and a.blocked(e[3])]
            assert len(bad)==7-n
            if age<4:
                a.upgrade_btn.invoke()
                assert history[-1]==ui.event(f'mus_shared_set_state_age{age+1}')
                assert a.age==age+1
                if age<3:
                    assert a.pl==1 and history[-2]==ui.param('mus_playlist_select',1)
            assert not errors,errors
        # Test direct jump 1 -> 3 and 4 -> 1
        a.ages[0].invoke();a.playlist(7);a.ages[2].invoke()
        assert a.age==3 and a.pl==1 and history[-1]==ui.event('mus_core_event_play_'+civ)
        a.ages[3].invoke();a.ages[0].invoke()
        assert a.age==1
        a.trigger(next(e for e in ui.INDEX if e[3]=='age_state / age_3'))
        a.trigger(next(e for e in ui.INDEX if e[3]=='mus_shared_set_state_age4'))
        assert a.age==4
    assert tested==300

    # Music-only library NA check (Age 4 has no playlist 7)
    a.choose('english');a.ages[3].invoke()
    a.tab(1);a.filter('switches');a.search.set('mus_playlist_7');r.update()
    cell=a.grid.winfo_children()[0]
    assert 'NA' in cell.winfo_children()[0]['text'] and not cell.bind('<Button-1>')
    a.tab(0)

    # Output selector & LAN URL display checks
    assert a.lan_copy_btn['state']=='disabled'
    a.done.put(('output_set',{'ok':True,'current':'lan','lan':{'active':True,'ip':'192.168.1.10','port':8766,'url':'http://192.168.1.10:8766/audio.flac'}}))
    a.poll();r.update()
    assert a.current_output=='lan' and a.lan_lbl['text']=='http://192.168.1.10:8766/audio.flac'
    assert a.lan_copy_btn['state']=='normal'
    with patch.object(r,'clipboard_clear') as clear, patch.object(r,'clipboard_append') as append:
        a.lan_copy_btn.invoke()
        clear.assert_called_once()
        append.assert_called_once_with('http://192.168.1.10:8766/audio.flac')
    a.done.put(('output_set',{'ok':True,'current':'default','lan':{'active':False,'url':''}}))
    a.poll();r.update()
    assert a.lan_copy_btn['state']=='disabled'
    assert a.intensity_scale.bind('<ButtonPress>')
    a.layers[2].invoke()
    assert a.intensity.get()==4100

    # Bilingual toggle & layout verification in both zh and en at 1010x700 and 1120x750
    for lang in ('en','zh'):
        a.lang_btns[lang].invoke()
        assert a.lang==lang
        assert r.title()==ui.I18N[lang]['win_title']
        assert a.title_lbl['text']==ui.I18N[lang]['app_title']
        assert a.tabs[0]['text'].strip()==ui.I18N[lang]['tabs'][0]
        assert a.tabs[1]['text'].strip()==ui.I18N[lang]['tabs'][1]
        assert a.sec_pl['text']==ui.I18N[lang]['sec_pl']
        assert a.na_hint['text']==ui.I18N[lang]['na_hint']
        assert a.ages[0].caption.endswith(ui.AGES_EN[0] if lang=='en' else ui.AGES[0])
        assert 'NA' in a.upgrade_btn['text'] and (ui.I18N[lang]['upgrade'] in a.upgrade_btn['text'])
        for b in a.cbuttons:
            assert b.winfo_reqwidth()<=b.winfo_width()+2, (lang, b['text'], b.winfo_reqwidth(), b.winfo_width())
        for geo in ('1010x740','1120x770'):
            r.geometry(geo);r.update()
            for col in a.panels[0].winfo_children():
                last=col.winfo_children()[-1]
                assert last.winfo_height()>=last.winfo_reqheight(), (lang, geo, last.winfo_height(), last.winfo_reqheight())
    r.destroy()
    print('PASS: all 15 civs, 60 age jumps, 300 playlists, native transitions, Chinese dynasty, NA library, zh/en toggle & layouts')
if __name__=='__main__':run()
