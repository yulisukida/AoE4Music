"""Exercise the live Tk controls with a deterministic, accelerated musical clock."""
from unittest.mock import patch
import companion as ui
from test_conductor import snapshot


def test():
    ui.ctypes.windll.user32.SetProcessDPIAware()
    root=ui.tk.Tk()
    root.attributes('-alpha',0)
    errors=[]
    root.report_callback_exception=lambda *exc:errors.append(exc)
    with patch.object(ui.threading.Thread,'start'):
        a=ui.App(root)
    try:
        root.update()
        a.ready=True
        a.choose('scots')
        a.combos[0].current(3);a.combos[1].current(0)
        a.option_changed(0)
        assert a.rotate.get() and a.options[2]==2
        a.queue_btn.invoke();a.queue_window.attributes('-alpha',0)
        order=a.order.copy()
        assert len(order)==len(set(order))==15 and set(order)==set(ui.CIVS)
        a.auto_btn.invoke()
        assert a.program.style=='simulation' and a.playing and a.random_locked
        assert a.order==order and a.civ=='scots'
        a.on_snapshot(snapshot(0),0)
        a.on_snapshot(snapshot(14),14)
        a.pause_btn.invoke()
        assert a.paused
        a.on_snapshot(dict(snapshot(14),paused=True),120)
        assert a.elapsed==14
        a.pause_btn.invoke()
        a.on_snapshot(snapshot(15),121)
        a.hold_btn.invoke()
        a.on_snapshot(snapshot(104),210)
        assert a.held and not a.paused and a.elapsed==14 and a.age==1
        a.hold_btn.invoke()
        a.on_snapshot(snapshot(106),212)
        a.on_snapshot(snapshot(110),216)
        assert a.elapsed==18
        # Test that an explicit manual takeover does not post a stop, reset
        # parameters or change any selections, even while paused.
        a.dispatch_auto('layer','tens')
        a.setage(2,target_pl=3)
        a.pause_btn.invoke()
        def state():
            return (a.civ,a.age,a.pl,a.mode,a.intensity.get(),a.paused,a.generation,a.elapsed,a.jobs.qsize())
        original=state()
        for lang in ('en','zh'):
            a.set_lang(lang)
            assert a.queue_rows[0]['bg']==ui.GOLD
            for b in (a.cbuttons[13],a.ages[1],a.plbuttons[2],a.layers[1]):
                assert b['bg']==ui.GOLD and b['disabledforeground']==ui.BG and 'NA' not in b['text']
            for b in (*a.cbuttons,*a.ages,*a.layers,*a.plbuttons,a.upgrade_btn,a.startbtn,a.tabs[1],a.dir_btn):
                assert b['state']=='disabled'
                b.invoke()
            a.choose('english');a.layer('exp');a.playlist(1);a.jump_age(4);a.upgrade()
            a.trigger(ui.INDEX[0]);a.play();a.tab(1)
            assert a.program and a.active_tab==0 and state()==original
        a.auto_btn.invoke()
        assert not a.program and not a.random_locked and state()==original
        a.pause_btn.invoke()
        a.layers[2].invoke()
        assert not a.program and a.playing and a.intensity.get()==4100
        assert ui.param('music_combat_intensity',4100) in a.jobs.queue[-1][1]
        a.auto_btn.invoke()
        for j in range(1,15):
            (a.next_civ if j%2 else a.shuffle_btn).invoke()
            assert a.order==order and a.civ==order[j] and a.queue_rows[j]['bg']==ui.GOLD
        a.skip(1,natural=True)
        second=a.order.copy()
        assert set(second)==set(order) and second[0]!=order[-1] and a.index==0
        a.prev_civ.invoke();assert a.order==order and a.civ==order[-1]
        a.next_civ.invoke();assert a.order==second and a.civ==second[0]
        a.close_queue()
        a.stop_btn.invoke()
        a.choose('scots')
        a.combos[2].current(0);a.option_changed(2)
        a.auto_btn.invoke()
        a.next_civ.invoke();assert a.civ=='viking' and a.program
        a.prev_civ.invoke();assert a.civ=='scots' and a.program
        a.auto_btn.invoke()
        a.auto_btn.invoke()
        seen=[]
        t=0
        for _ in range(15):
            name=a.civ
            seen.append(name)
            initial=a.pl
            changed=False
            for i in range(0,550,4):
                t+=4
                if a.program.phase=='outro':
                    a.on_snapshot(dict(ok=True,playing_id=0),t)
                    break
                a.on_snapshot(snapshot(i),t)
                assert str(a.pl) in a.config_for()['lists']
                assert a.program.age==a.age and a.program.playlist==a.pl
                if a.age==1 and a.pl!=initial:changed=True
            else:raise AssertionError(('stuck',name,a.age))
            if name=='english':assert changed
        assert len(set(seen))==15 and not a.playing and not a.program
        a.auto_btn.invoke()
        assert a.program and a.index==0 and len(a.order)==15 and a.order[0]==seen[-1]
        a.stop_btn.invoke()
        a.combos[2].current(2);a.option_changed(2)
        a.auto_btn.invoke()
        assert len(set(a.order))==15 and a.rotate.get()
        a.stop_btn.invoke()
        assert not a.playing and not a.program and not a.paused
        a.combos[2].current(0);a.option_changed(2)
        a.choose('english')
        for _ in range(2):
            order=[]
            for _ in range(15):
                last=a.civ
                a.shuffle_btn.invoke()
                assert a.civ!=last and a.playing and not a.program
                order.append(a.civ)
            assert set(order)==set(ui.CIVS) and order==a.order
        for opt in range(5):
            a.combos[0].current(opt);a.option_changed(0)
            a.combos[2].current(0);a.option_changed(2)
            a.auto_btn.invoke()
            assert a.program.style==ui.STYLES[opt]
            if opt==3:
                a.ages[3].invoke()
                assert a.program and a.random_locked
                a.auto_btn.invoke()
            a.ages[3].invoke()
            assert a.program is None and a.age==4
        assert not errors,errors
        print('PASS: 15-civ cycle, two shuffle rounds, queue preview, lock, five styles, pause, hold and manual takeover')
    finally:
        root.destroy()


if __name__=='__main__':
    test()
