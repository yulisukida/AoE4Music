"""Desktop controls for the local Wwise player. All control IDs come from the catalog."""
import ctypes, json, math, os, re, socket, subprocess, sys, time
try:
    import winreg
except ImportError:
    winreg=None
from pathlib import Path
from http.client import HTTPConnection
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk
from functools import partial
import threading, queue

FROZEN=getattr(sys,'frozen',False)
APP_DIR=Path(sys.executable if FROZEN else __file__).resolve().parent
BUNDLE_DIR=Path(getattr(sys,'_MEIPASS',APP_DIR)).resolve()
DATA_DIR=(Path(os.environ.get('APPDATA',str(APP_DIR)))/'ImperialOpus') if FROZEN else APP_DIR
DATA_DIR.mkdir(parents=True,exist_ok=True)
CONFIG_PATH=DATA_DIR/'config.json'
LOG_PATH=DATA_DIR/'player.log'
ROOT=BUNDLE_DIR
CAT=json.loads((BUNDLE_DIR/'audio_catalog.json').read_text(encoding='utf8'))
EVENTS=CAT['events']
CIVS=dict(english=('英格兰','eng'),chinese=('中国','chi'),french=('法兰西','fre'),
          hre=('神圣罗马帝国','hre'),mongols=('蒙古','mon'),rus=('罗斯','rus'),
          abbasid=('阿拔斯','abb'),sultanate=('德里苏丹国','sul'),ottoman=('奥斯曼','ott'),
          malian=('马里','mal'),byzantine=('拜占庭','byz'),japanese=('日本','jpn'),
          jin=('金','jin'),scots=('苏格兰','sco'),viking=('维京','vik'))
CIVS_EN=dict(english='English',chinese='Chinese',french='French',hre='Holy Roman',
             mongols='Mongols',rus='Rus',abbasid='Abbasid',sultanate='Delhi Sultanate',
             ottoman='Ottomans',malian='Malians',byzantine='Byzantines',japanese='Japanese',
             jin='Jin',scots='Scots',viking='Vikings')
CIVS_EN_FULL={**CIVS_EN,'hre':'Holy Roman Empire'}
AGES=['黑暗时代','封建时代','城堡时代','帝王时代']
AGES_EN=['Dark Age','Feudal Age','Castle Age','Imperial Age']
LAYERS={'exp':'采集探索','tens':'局势紧张','tens_comb':'进入战斗','tens_comb_rare':'激烈战斗',
        'comb':'纯战斗','rare':'稀有战斗','exp_rare':'探索＋稀有','tens_rare':'紧张＋稀有','comb_rare':'战斗＋稀有'}
LAYERS_EN={'exp':'Explore','tens':'Tension','tens_comb':'Enter Combat','tens_comb_rare':'Intense Combat',
           'comb':'Combat Only','rare':'Rare Combat','exp_rare':'Explore + Rare',
           'tens_rare':'Tension + Rare','comb_rare':'Combat + Rare'}
KINDS=['events','states','switches','parameters']
MUSIC_STATES={'age_state','mus_layers_state','mus_loop_end_state','is_music_playing',
              'mus_fe_layers_state','game_flow_states','game_mode'}
MUSIC_SWITCHES={'mus_civs','mus_playlist_switch','fe_mus_civs','mus_frontend_count_switch','mus_mogol_drum'}
MUSIC_PARAMS={'musicvolume','mastervolume','music_combat_intensity','music_combat_intensity_override',
              'mus_playlist_select','mus_frontend_count','mongol_drums_ducker','overall_sidechain_music'}

I18N={
    'zh':{
        'win_title':'帝国乐章   ·   Age of Empires IV',
        'app_title':'  帝国乐章',
        'stop_btn':' ■  停止全部 ',
        'tabs':('演奏面板','音乐指令库'),
        'sec_civ':'01    文明曲库     /     15',
        'sec_age':'02    时代进程',
        'sec_layer':'03    音乐分层',
        'sec_pl':'04    播放列表',
        'start':'▶    从黑暗时代开始',
        'restart':'▶    从黑暗时代重新开始',
        'vol':'音乐音量',
        'out_lbl':'音频输出设备',
        'out_default':'系统默认设备',
        'out_lan':'虚拟声卡（局域网转发）',
        'out_sys_def':'（默认）',
        'lan_idle':'选择虚拟声卡即可开启局域网转发',
        'lan_copy':'复制',
        'lan_copied':'已复制局域网音频地址',
        'intensity':'战斗强度',
        'upgrade':'↑  升至下一时代（触发过渡音乐）',
        'playing':'播放中',
        'idle':'待播放',
        'check_log':'请检查引擎日志',
        'stop_sent':'结束事件已发送',
        'na_hint':'NA  ·  当前文明或时代无对应分支。切换时代时，无效列表自动回到 1。',
        'kinds':{'events':'音乐事件','states':'状态','switches':'开关','parameters':'参数'},
        'search':'  搜索名称 / ID',
        'prev':'‹  上一页',
        'next':'下一页  ›',
        'counter':'{} 项    {} / {}',
        'lib_hint':'点击即发送。仅包含音乐相关原生指令。',
        'rtpc_title':'设置实时参数',
        'bad_pl':'NA   ·   请选择当前时代可用的整数列表编号',
        'loading':'正在加载高音质银行…',
        'ready':'引擎就绪   ·   选择文明后点击开始',
        'sent_prefix':'已发送   ·   ',
        'stop_all':'全部停止',
        'max_age':'已到帝王时代',
        'reset_pl1':'   ·   已切回列表 1',
        'pl_msg':'播放列表 {}',
        'port_busy':'8765 端口已占用，请先关闭已运行的播放器',
        'start_fail':'引擎启动失败，请检查 player.log',
        'exited':'引擎已退出，请检查 player.log',
        'blk_empty':'事件没有动作',
        'blk_pl':'当前时代没有该列表',
        'blk_layer':'列表没有该分层',
        'sec_dir':'05    游戏音频目录',
        'dir_btn':'选择目录…',
        'dir_unset':'未找到游戏目录，请点击右侧按钮选择',
        'dir_hint':'可直接选择 Age of Empires IV 游戏目录、cardinal 或本地 assets 文件夹，无需提取',
        'dir_dialog':'选择《帝国时代 IV》游戏目录或 assets 文件夹',
        'dir_bad_title':'目录无效',
        'dir_bad_msg':'所选目录中未找到 audio/Media 与 audiohigh/Media。\n请选择《帝国时代 IV》安装目录（Age of Empires IV 或 cardinal）或本地 assets 文件夹。',
        'need_dir':'请先在右侧“游戏音频目录”中选择《帝国时代 IV》目录或 assets 文件夹',
    },
    'en':{
        'win_title':'Imperial Opus   ·   Age of Empires IV',
        'app_title':'  Imperial Opus',
        'stop_btn':' ■  Stop All ',
        'tabs':('Player','Music Library'),
        'sec_civ':'01    CIVILIZATIONS     /     15',
        'sec_age':'02    AGE PROGRESSION',
        'sec_layer':'03    MUSIC LAYERS',
        'sec_pl':'04    PLAYLISTS',
        'start':'▶    Start from Dark Age',
        'restart':'▶    Restart from Dark Age',
        'vol':'Music Volume',
        'out_lbl':'Audio Output',
        'out_default':'System Default',
        'out_lan':'Virtual Audio (LAN Stream)',
        'out_sys_def':' (Default)',
        'lan_idle':'Select Virtual Audio to stream over LAN',
        'lan_copy':'Copy',
        'lan_copied':'Copied LAN audio stream URL',
        'intensity':'Combat Intensity',
        'upgrade':'↑  Advance Age (Plays Transition Music)',
        'playing':'Playing',
        'idle':'Ready',
        'check_log':'Check engine log',
        'stop_sent':'Stop event sent',
        'na_hint':'NA  ·  Unavailable for current civilization or age. Invalid playlists reset to 1 on age change.',
        'kinds':{'events':'Music Events','states':'States','switches':'Switches','parameters':'Parameters'},
        'search':'  Search Name / ID',
        'prev':'‹  Prev',
        'next':'Next  ›',
        'counter':'{} items    {} / {}',
        'lib_hint':'Click to send. Contains music-related native commands only.',
        'rtpc_title':'Set RTPC Parameter',
        'bad_pl':'NA   ·   Select a valid integer playlist number for this age',
        'loading':'Loading high-quality soundbanks…',
        'ready':'Engine ready   ·   Select a civilization and press Start',
        'sent_prefix':'Sent   ·   ',
        'stop_all':'Stop all',
        'max_age':'Already in Imperial Age',
        'reset_pl1':'   ·   Reset to Playlist 1',
        'pl_msg':'Playlist {}',
        'port_busy':'Port 8765 is in use; close any running player first',
        'start_fail':'Engine startup failed; check player.log',
        'exited':'Engine exited unexpectedly; check player.log',
        'blk_empty':'Event has no actions',
        'blk_pl':'Playlist unavailable for current age',
        'blk_layer':'Layer unavailable for current playlist',
        'sec_dir':'05    AUDIO SOURCE',
        'dir_btn':'Browse…',
        'dir_unset':'Game folder not found — click Browse to select',
        'dir_hint':'Select Age of Empires IV, cardinal, or local assets folder directly — no extraction needed',
        'dir_dialog':'Select Age of Empires IV Game Folder or assets Folder',
        'dir_bad_title':'Invalid Folder',
        'dir_bad_msg':'Could not find audio/Media and audiohigh/Media.\nPlease select your Age of Empires IV folder (or cardinal / assets).',
        'need_dir':'Please select your Age of Empires IV or assets folder under Audio Source',
    }
}

WORDS=dict(wonder='奇观',play='播放',stop='停止',campaign='战役',age='时代',state='状态',set='设置',
           fe='主菜单',frontend='主菜单',shared='通用',loop='循环',outro='尾声',intro='序曲',
           combat='战斗',intensity='强度',threat='威胁',default='默认',main='主',theme='主题曲',
           drum='战鼓',drums='战鼓',mongol='蒙古',cavalry='骑兵',infantry='步兵',retreat='撤退',
           finalbattle='决战',dry='干声',credits='制作名单',lobby='大厅',trans='过渡',victory='胜利',
           defeat='失败',replay='回放',all='全部',civs='文明',civ='文明',exp='探索',comb='战斗',
           tens='紧张',rare='稀有',post='战后',mute='静音',volume='音量',reset='重置',
           playlist='播放列表',select='选择',musicvolume='音乐音量',mastervolume='主音量',
           count='计数',override='覆盖',ducker='闪避',sidechain='侧链',overall='全局',
           music='音乐',map='地图',enter='进入',transition='过渡',countdown='倒计时',mix='混音',
           forced='强制',tension='紧张',gamemode='游戏模式',gameplay='对局',mp='多人',
           short='短',event='',core='',mus='',camp='战役',cust='',nis='过场')
EN_WORDS=dict(fe='FrontEnd',mp='Multiplayer',hre='HRE',exp='Explore',comb='Combat',tens='Tension',
              rare='Rare',trans='Transition',civs='Civs',civ='Civ',gamemode='Game Mode',
              musicvolume='Music Volume',mastervolume='Master Volume',finalbattle='Final Battle',
              age1='Age 1',age2='Age 2',age3='Age 3',age4='Age 4',
              event='',core='',mus='',camp='Campaign',cust='',nis='Cutscene')
for key,(cn,code) in CIVS.items():
    WORDS[key]=WORDS[code]=cn
    EN_WORDS[key]=EN_WORDS[code]=CIVS_EN_FULL[key]

def title(n,lang='zh'):
    if lang=='en':
        parts=[]
        for w in n.split('_'):
            lw=w.lower()
            mapped=EN_WORDS.get(lw,w.capitalize())
            if mapped:parts.append(mapped)
        return ' '.join(parts) or n
    return ' '.join(filter(None,(WORDS.get(w.lower(),w) for w in n.split('_')))) or n

def event(name):return ('event',dict(id=EVENTS[name]['id']))
def param(name,v):return ('rtpc',dict(id=CAT['parameters'][name],value=float(v)))
def group(kind,name,value):
    g=CAT[kind][name];sid=g['values'][value]
    if kind=='states':return ('state',dict(group_id=g['id'],state_id=sid))
    if 'rtpc' in g:
        return ('rtpc',dict(id=g['rtpc'],value=g['inputs'].get(str(sid),0)))
    return ('switch',dict(group_id=g['id'],switch_id=sid))
def state(n,v):return group('states',n,v)
STOP=('stop',{})
def volume_cmds(vol):
    v=max(0,min(150,int(vol)))
    return [param('musicvolume',min(100,v)),('gain',dict(value=round(max(1.0,v/100.0),4)))]
def opening(civ,vol,playlist,age=1,layer='exp',intensity=0):
    return [STOP,state('game_flow_states','Gameplay'),state('game_mode','mp'),
            group('switches','mus_civs',CIVS[civ][1]),*volume_cmds(vol),
            param('mus_playlist_select',playlist),state('age_state',f'age_{age}'),state('mus_layers_state',layer),
            param('music_combat_intensity',intensity),event('mus_core_event_play_'+civ)]
def send(cmd,method='POST'):
    path,data=cmd
    h=HTTPConnection('127.0.0.1',8765,timeout=3)
    try:
        if method=='GET':
            h.request('GET','/'+path,headers={'Host':'127.0.0.1:8765'})
        else:
            h.request('POST','/'+path,json.dumps(data,allow_nan=False),{'Content-Type':'application/json'})
        r=h.getresponse(); result=json.loads(r.read())
        if r.status!=200 or not result.get('ok'):raise RuntimeError(str(result))
        return result
    finally:h.close()

def find_wrapper_exe():
    for p in (BUNDLE_DIR/'wwise_wrapper.exe',APP_DIR/'build/Release/wwise_wrapper.exe',APP_DIR/'wwise_wrapper.exe'):
        if p.exists():return p
    return APP_DIR/'build/Release/wwise_wrapper.exe'

def normalize_audio_dir(path):
    if not path:return None
    p=Path(path)
    if not p.exists():return None
    for c in (p,p/'cardinal',p/'assets',p.parent,p.parent.parent):
        if (c/'audio'/'Media').is_dir() and (c/'audiohigh'/'Media').is_dir():
            return c.resolve()
    return None

def load_config():
    try:return json.loads(CONFIG_PATH.read_text(encoding='utf8'))
    except (OSError,ValueError):return {}

def save_config(cfg):
    try:
        DATA_DIR.mkdir(parents=True,exist_ok=True)
        CONFIG_PATH.write_text(json.dumps(cfg,ensure_ascii=False,indent=2),encoding='utf8')
    except OSError:pass

def detect_audio_dir():
    saved=normalize_audio_dir(load_config().get('audio_dir'))
    if saved:return saved
    local=normalize_audio_dir(APP_DIR/'assets')
    if local:return local
    steam_roots=[]
    if winreg is not None:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r'Software\Valve\Steam') as k:
                val,_=winreg.QueryValueEx(k,'SteamPath')
                if val:steam_roots.append(Path(val))
        except OSError:pass
    steam_roots.extend([Path(r'C:\Program Files (x86)\Steam'),Path(r'C:\Program Files\Steam')])
    lib_roots=list(steam_roots)
    for sr in steam_roots:
        vdf=sr/'steamapps'/'libraryfolders.vdf'
        if vdf.is_file():
            try:
                txt=vdf.read_text(encoding='utf8',errors='ignore')
                for m in re.finditer(r'"path"\s+"([^"]+)"',txt):
                    lib_roots.append(Path(m.group(1).replace('\\\\','\\')))
            except OSError:pass
    for d in ('C','D','E','F','G','H'):
        lib_roots.extend([Path(rf'{d}:\SteamLibrary'),Path(rf'{d}:\Steam'),Path(rf'{d}:\XboxGames\Age of Empires IV\Content')])
    for root in lib_roots:
        for sub in (root/'steamapps'/'common'/'Age of Empires IV'/'cardinal',root/'cardinal',root):
            found=normalize_audio_dir(sub)
            if found:return found
    return None

def worker(jobs,done,initial_audio_dir=None):
    proc=None
    def stop_proc():
        nonlocal proc
        if proc and proc.poll() is None:
            try:
                if proc.stdin:proc.stdin.close()
                proc.wait(5)
            except (OSError,subprocess.TimeoutExpired):
                proc.terminate()
                try:proc.wait(2)
                except subprocess.TimeoutExpired:pass
        proc=None
    def start_proc(audio_dir):
        nonlocal proc
        stop_proc()
        for _ in range(20):
            with socket.socket() as s:
                if s.connect_ex(('127.0.0.1',8765))!=0:break
            time.sleep(.1)
        else:
            done.put(('fatal','port_busy'));return False
        wrapper=find_wrapper_exe()
        if not wrapper.exists():
            done.put(('fatal','start_fail'));return False
        with LOG_PATH.open('wb') as log:
            proc=subprocess.Popen([str(wrapper),str(audio_dir),'--desktop'],
                      cwd=str(DATA_DIR),stdin=subprocess.PIPE,stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW)
            deadline=time.monotonic()+25
            while True:
                if proc.poll()!=None or time.monotonic()>deadline:
                    stop_proc();done.put(('fatal','start_fail'));return False
                try:
                    send(STOP);break
                except OSError:time.sleep(.12)
        done.put(('ready','ready'))
        try:
            done.put(('devices',send(('devices',None),'GET')))
        except Exception:pass
        return True
    try:
        if initial_audio_dir:start_proc(initial_audio_dir)
        else:done.put(('need_dir','need_dir'))
        while True:
            try:job=jobs.get(timeout=.4)
            except queue.Empty:
                if proc is not None and proc.poll()!=None:
                    proc=None;done.put(('fatal','exited'))
                continue
            if job is None:break
            label,cmds=job
            if label=='__reload__':
                done.put(('loading',''))
                start_proc(cmds)
                continue
            if proc is None:
                done.put(('need_dir','need_dir'))
                continue
            try:
                if label=='__refresh_devices__':
                    done.put(('devices',send(('devices',None),'GET')))
                elif label=='__set_output__':
                    res=send(('output',cmds))
                    done.put(('output_set',res))
                else:
                    for cmd in cmds:send(cmd)
                    done.put(('ok',label))
            except Exception as error:done.put(('error',str(error)))
    except Exception as e:done.put(('fatal',str(e)))
    finally:stop_proc()

BG='#0e1824';PANEL='#162535';BUTTON='#24394b';ACTIVE='#3a566b';GOLD='#e6bd78';TEXT='#eef2f3';MUTED='#a7bdca';GREEN='#85d5bd'
FONT='Microsoft YaHei UI'
def frame(p,bg=PANEL,**kw):return tk.Frame(p,bg=bg,**kw)
def label(p,t,size=11,color=TEXT,bold=False,**kw):
    return tk.Label(p,text=t,bg=p['bg'],fg=color,font=(FONT,-size,'bold' if bold else 'normal'),anchor='w',pady=0,**kw)
def button(p,t,fn,size=14,primary=False):
    return tk.Button(p,text=t,command=fn,font=(FONT,-size,'bold' if primary else 'normal'),
        bg=GOLD if primary else BUTTON,fg=BG if primary else TEXT,activebackground=ACTIVE,
        activeforeground=TEXT,relief='flat',bd=0,pady=4,padx=6,cursor='hand2',highlightthickness=0)
def select(b,on):
    b.configure(bg=GOLD if on else BUTTON,fg=BG if on else TEXT)
def set_caption(b,text):
    b.caption=text
    b.configure(text=text)
def row(p,items,cols,size=14):
    f=frame(p,p['bg']);f.pack(fill='x',pady=2)
    for c in range(cols):f.columnconfigure(c,weight=1,uniform='col')
    result=[]
    for i,(text,func) in enumerate(items):
        b=button(f,text,func,size);b.grid(row=i//cols,column=i%cols,sticky='ew',padx=3,pady=2);result.append(b)
    return result

def entries():
    for n,e in EVENTS.items():
        if not n.startswith('mus_') or 'stinger' in n or 'sting' in n or n.startswith('mus_core_event_wonder_trans_'):continue
        yield 'events',title(n,'zh'),title(n,'en'),n,str(e['id']),event(n)
    for k,allowed in [('states',MUSIC_STATES),('switches',MUSIC_SWITCHES)]:
        for n,g in CAT[k].items():
            if n not in allowed:continue
            for v,i in g['values'].items():
                if n=='age_state' and v in ('age_1_2','age_2_3','age_3_4'):continue
                yield k,title(v,'zh'),title(v,'en'),n+' / '+v,f"{g['id']} · {i}",group(k,n,v)
    for n,i in CAT['parameters'].items():
        if n not in MUSIC_PARAMS:continue
        yield 'parameters',title(n,'zh'),title(n,'en'),n,str(i),None
INDEX=list(entries())
LAYEREVENT={f'mus_combat_intensity_state_{k}':k for k in LAYERS}
AGEEVENT={f'mus_shared_set_state_age{i}':i for i in range(1,5)}
def availability(b,enabled,chosen=False):
    if not hasattr(b,'caption'):b.caption=b['text']
    b.configure(text=b.caption if enabled else b.caption+'  NA',
                state='normal' if enabled else 'disabled',disabledforeground='#919ba3',
                cursor='hand2' if enabled else 'arrow')
    if enabled:select(b,chosen)
    else:b.configure(bg='#293039')

class App:
    def __init__(self,r):
        self.audit=json.loads((ROOT/'availability.json').read_text(encoding='utf8'))
        self.lang='zh'
        self.r=r;r.title(self.t('win_title'));r.configure(bg=BG)
        r.geometry('1120x770');r.minsize(1010,740)
        if (ROOT/'companion.ico').exists(): r.iconbitmap(str(ROOT/'companion.ico'))
        self.jobs=queue.Queue();self.done=queue.Queue();self.ready=False
        self.civ='english';self.age=1;self.mode='exp';self.playing=False
        self.info_state='normal';self.last_status=('loading','');self.pending={};self.page=0
        self.slider_labels={}

        top=frame(r,BG);top.pack(fill='x',padx=25,pady=(12,10))
        crown=label(top,'♜',35,GOLD);crown.configure(font=('Segoe UI Symbol',-35));crown.pack(side='left')
        self.title_lbl=label(top,self.t('app_title'),23,TEXT,True);self.title_lbl.pack(side='left')
        lang_wrap=frame(top,GOLD,padx=1,pady=1);lang_wrap.pack(side='left',padx=(16,10))
        self.lang_btns={}
        for code,txt in [('zh','中文'),('en','EN')]:
            b=tk.Button(lang_wrap,text=txt,command=partial(self.set_lang,code),
                        font=(FONT,-13,'bold'),bg=PANEL,fg=TEXT,activebackground=ACTIVE,
                        activeforeground=TEXT,relief='flat',bd=0,padx=10,pady=3,cursor='hand2',highlightthickness=0)
            b.pack(side='left');self.lang_btns[code]=b
        label(top,'  AOE IV  /  MUSIC',11,GOLD).pack(side='left')
        self.stop_btn=button(top,self.t('stop_btn'),self.stop);self.stop_btn.pack(side='right')
        self.tabs=[]
        for i in (1,0):
            b=button(top,'  '+self.t('tabs')[i]+'  ',partial(self.tab,i));b.pack(side='right',padx=(0,9));self.tabs.insert(0,b)

        self.status=label(r,self.t('loading'),13,GREEN);self.status.pack(side='bottom',fill='x',padx=28,pady=10)
        self.panels=[frame(r,BG),frame(r,BG)]
        left=frame(self.panels[0],padx=18,pady=10);left.pack(side='left',fill='both',padx=(0,12))
        right=frame(self.panels[0],padx=18,pady=10);right.pack(side='right',fill='both',expand=True)

        self.sec_civ=label(left,self.t('sec_civ'),14,GOLD,True);self.sec_civ.pack(fill='x')
        self.cbuttons=row(left,[(self.civ_name(c),partial(self.choose,c)) for c in CIVS],2,14)
        left.configure(width=335);left.pack_propagate(False)
        self.now=label(left,self.civ_name('english',True),24,TEXT,True);self.now.pack(fill='x',pady=(4,0))
        self.info=label(left,'',13,MUTED);self.info.pack(fill='x',pady=(2,6))
        self.startbtn=button(left,self.t('start'),self.play,16,True);self.startbtn.pack(fill='x',ipady=1)
        self.volume=self.slider(left,'vol',150,70,'musicvolume')
        self.devices=[{'id':'default','mode':'default','device_id':0,'is_default':True},
                      {'id':'lan','mode':'lan','device_id':0,'is_default':False}]
        self.current_output='default';self.lan_info={'active':False,'url':''}
        out_hdr=frame(left);out_hdr.pack(fill='x',pady=(4,2))
        self.out_lbl=label(out_hdr,self.t('out_lbl'),13,MUTED);self.out_lbl.pack(side='left')
        self.out_refresh_btn=button(out_hdr,'↻',self.refresh_devices,12)
        self.out_refresh_btn.configure(pady=1,padx=6);self.out_refresh_btn.pack(side='right')
        st=ttk.Style(r);st.theme_use('clam')
        st.configure('Dark.TCombobox',fieldbackground=BUTTON,background=BUTTON,foreground=TEXT,
                     arrowcolor=GOLD,borderwidth=0,relief='flat',padding=4)
        st.map('Dark.TCombobox',fieldbackground=[('readonly',BUTTON)],foreground=[('readonly',TEXT)],
               selectbackground=[('readonly',BUTTON)],selectforeground=[('readonly',TEXT)])
        r.option_add('*TCombobox*Listbox*Background',PANEL)
        r.option_add('*TCombobox*Listbox*Foreground',TEXT)
        r.option_add('*TCombobox*Listbox*selectBackground',GOLD)
        r.option_add('*TCombobox*Listbox*selectForeground',BG)
        self.out_var=tk.StringVar()
        self.out_combo=ttk.Combobox(left,textvariable=self.out_var,state='readonly',style='Dark.TCombobox',font=(FONT,-12))
        self.out_combo.pack(fill='x',pady=(0,4))
        self.out_combo.bind('<<ComboboxSelected>>',lambda *_:self.select_output())
        lan_row=frame(left);lan_row.pack(fill='x',pady=(2,0))
        self.lan_copy_btn=button(lan_row,self.t('lan_copy'),self.copy_lan_url,11)
        self.lan_copy_btn.configure(pady=2,padx=8);self.lan_copy_btn.pack(side='right')
        self.lan_lbl=label(lan_row,self.t('lan_idle'),11,MUTED)
        self.lan_lbl.pack(side='left',fill='x',expand=True)
        self.render_devices()

        self.sec_age=label(right,self.t('sec_age'),14,GOLD,True);self.sec_age.pack(fill='x')
        self.ages=row(right,[(f'{roman}   {self.age_name(i+1)}',partial(self.jump_age,i+1)) for i,roman in enumerate(['Ⅰ','Ⅱ','Ⅲ','Ⅳ'])],4)
        self.upgrade_btn=button(right,self.t('upgrade'),self.upgrade,13);self.upgrade_btn.pack(fill='x',padx=3,pady=(2,0))
        self.sec_layer=label(right,self.t('sec_layer'),14,GOLD,True);self.sec_layer.pack(fill='x',pady=(14,0))
        self.layers=row(right,[(self.layer_name(k),partial(self.layer,k)) for k in LAYERS],3)
        self.intensity=self.slider(right,'intensity',10000,0,'music_combat_intensity',readonly=True)
        self.sec_pl=label(right,self.t('sec_pl'),14,GOLD,True);self.sec_pl.pack(fill='x',pady=(14,0))
        self.plbuttons=row(right,[(str(i),partial(self.playlist,i)) for i in range(1,8)],7,13)
        self.pl=1;select(self.plbuttons[0],True)
        self.na_hint=label(right,self.t('na_hint'),12,MUTED);self.na_hint.pack(fill='x',pady=(10,0))
        self.sec_dir=label(right,self.t('sec_dir'),14,GOLD,True);self.sec_dir.pack(fill='x',pady=(14,0))
        dir_row=frame(right);dir_row.pack(fill='x',pady=(4,0))
        self.dir_btn=button(dir_row,self.t('dir_btn'),self.choose_audio_dir,12)
        self.dir_btn.pack(side='right',padx=(8,0))
        self.dir_lbl=label(dir_row,'',12,TEXT)
        self.dir_lbl.pack(side='left',fill='x',expand=True)
        self.dir_hint=label(right,self.t('dir_hint'),11,MUTED);self.dir_hint.pack(fill='x',pady=(3,0))

        self.audio_dir=detect_audio_dir()
        self.last_status=('loading','') if self.audio_dir else ('need_dir','need_dir')
        self.library()
        self.set_lang('zh')
        self.choose('english');self.reset();self.tab(0)
        self.thread=threading.Thread(target=worker,args=(self.jobs,self.done,self.audio_dir),daemon=True);self.thread.start()
        self.poll();r.protocol('WM_DELETE_WINDOW',self.close);r.bind('<Escape>',lambda _:self.stop())

    def t(self,key):return I18N[self.lang][key]
    def civ_name(self,civ,full=False):
        if self.lang=='en':return CIVS_EN_FULL[civ] if full else CIVS_EN[civ]
        return CIVS[civ][0]
    def age_name(self,age):return (AGES_EN if self.lang=='en' else AGES)[age-1]
    def layer_name(self,k):return (LAYERS_EN if self.lang=='en' else LAYERS)[k]

    def set_lang(self,lang):
        if lang not in I18N:return
        self.lang=lang
        self.r.title(self.t('win_title'))
        self.title_lbl.configure(text=self.t('app_title'))
        for code,b in self.lang_btns.items():
            b.configure(bg=GOLD if code==lang else PANEL,fg=BG if code==lang else TEXT)
        self.stop_btn.configure(text=self.t('stop_btn'))
        for i,b in enumerate(self.tabs):b.configure(text='  '+self.t('tabs')[i]+'  ')
        self.sec_civ.configure(text=self.t('sec_civ'))
        for b,c in zip(self.cbuttons,CIVS):b.configure(text=self.civ_name(c))
        self.now.configure(text=self.civ_name(self.civ,True))
        self.startbtn.configure(text=self.t('restart' if self.playing else 'start'))
        for k,(lbl,ikey) in self.slider_labels.items():lbl.configure(text=self.t(ikey))
        self.sec_age.configure(text=self.t('sec_age'))
        for i,(b,roman) in enumerate(zip(self.ages,['Ⅰ','Ⅱ','Ⅲ','Ⅳ']),1):
            set_caption(b,f'{roman}   {self.age_name(i)}')
        set_caption(self.upgrade_btn,self.t('upgrade'))
        self.sec_layer.configure(text=self.t('sec_layer'))
        for k,b in zip(LAYERS,self.layers):set_caption(b,self.layer_name(k))
        self.sec_pl.configure(text=self.t('sec_pl'))
        self.na_hint.configure(text=self.t('na_hint'))
        self.sec_dir.configure(text=self.t('sec_dir'))
        self.dir_btn.configure(text=self.t('dir_btn'))
        self.dir_hint.configure(text=self.t('dir_hint'))
        self.render_audio_dir()
        for k,b in zip(KINDS,self.filters):b.configure(text=self.t('kinds')[k])
        self.search_lbl.configure(text=self.t('search'))
        self.prev_btn.configure(text=self.t('prev'))
        self.next_btn.configure(text=self.t('next'))
        self.lib_hint.configure(text=self.t('lib_hint'))
        self.out_lbl.configure(text=self.t('out_lbl'))
        self.lan_copy_btn.configure(text=self.t('lan_copy'))
        self.render_devices()
        self.render_status()
        self.refresh()
        self.draw(self.page)

    def render_status(self):
        k,msg=self.last_status
        if k=='loading':
            self.status.configure(text=self.t('loading'),fg=GREEN)
        elif k=='ready':
            self.status.configure(text=self.t('ready'),fg=GREEN)
        elif k=='ok':
            self.status.configure(text=(self.t('sent_prefix')+msg)[:110],fg=GREEN)
        elif k=='info_key':
            self.status.configure(text=self.t(msg),fg=GREEN)
        elif k=='warn_key':
            self.status.configure(text=self.t(msg),fg='#ffa098')
        elif k=='fatal':
            text=self.t(msg) if msg in I18N[self.lang] else msg
            self.status.configure(text=text[:110],fg='#ffa098')
        elif k=='need_dir':
            self.status.configure(text=self.t('need_dir'),fg=GOLD)
        elif k=='error':
            self.status.configure(text=msg[:110],fg='#ffa098')

    def format_dir_path(self,p):
        if not p:return self.t('dir_unset')
        s=str(p)
        if len(s)<=58:return s
        return s[:16]+'…'+s[-39:]

    def render_audio_dir(self):
        if self.audio_dir:
            self.dir_lbl.configure(text=self.format_dir_path(self.audio_dir),fg=TEXT)
            self.dir_btn.configure(bg=BUTTON,fg=TEXT)
        else:
            self.dir_lbl.configure(text=self.t('dir_unset'),fg='#ffa098')
            self.dir_btn.configure(bg=GOLD,fg=BG)

    def choose_audio_dir(self):
        chosen=filedialog.askdirectory(parent=self.r,title=self.t('dir_dialog'),
                                       initialdir=str(self.audio_dir) if self.audio_dir else None)
        if not chosen:return
        resolved=normalize_audio_dir(Path(chosen))
        if resolved is None:
            messagebox.showwarning(self.t('dir_bad_title'),self.t('dir_bad_msg'),parent=self.r)
            return
        cfg=load_config();cfg['audio_dir']=str(resolved);save_config(cfg)
        self.audio_dir=resolved;self.ready=False;self.playing=False
        self.reset();self.startbtn.configure(text=self.t('start'))
        self.last_status=('loading','');self.render_status();self.render_audio_dir()
        self.jobs.put(('__reload__',str(resolved)))

    def slider(self,p,ikey,maximum,start,key,readonly=False):
        f=frame(p);f.pack(fill='x',pady=(9,0))
        suffix='%' if key=='musicvolume' else ''
        val=label(f,str(start)+suffix,14,GOLD,True);val.pack(side='right')
        lbl=label(f,self.t(ikey),13,MUTED);lbl.pack(side='left')
        self.slider_labels[key]=(lbl,ikey)
        v=tk.IntVar(value=start)
        def changed(*_):
            val.configure(text=str(v.get())+suffix)
            if readonly:return
            if key in self.pending:self.r.after_cancel(self.pending.pop(key))
            def dispatch():
                self.pending.pop(key,None)
                if key=='musicvolume':self.submit(self.t(ikey)+'  '+str(v.get())+'%',*volume_cmds(v.get()))
                else:self.submit(self.t(ikey)+'  '+str(v.get()),param(key,v.get()))
            self.pending[key]=self.r.after(65,dispatch)
        sc=tk.Scale(p,variable=v,from_=0,to=maximum,orient='horizontal',showvalue=False,
                    bg=PANEL,activebackground=GOLD if readonly else TEXT,fg=GOLD,troughcolor=BUTTON,
                    highlightthickness=0,sliderlength=20,width=13,relief='flat',bd=0,sliderrelief='flat',
                    takefocus=0 if readonly else 1,cursor='arrow' if readonly else 'hand2')
        sc.pack(fill='x',pady=4)
        if readonly:
            for ev in ('<ButtonPress>','<B1-Motion>','<ButtonRelease>','<MouseWheel>','<Key>'):
                sc.bind(ev,lambda _:'break')
            self.intensity_scale=sc
        v.trace_add('write',changed);val.configure(text=str(start)+suffix)
        return v

    def device_label(self,d):
        if d['mode']=='default':return self.t('out_default')
        if d['mode']=='lan':return self.t('out_lan')
        return d.get('name','')+(self.t('out_sys_def') if d.get('is_default') else '')

    def render_devices(self):
        names=[self.device_label(d) for d in self.devices]
        self.out_combo['values']=names
        idx=next((i for i,d in enumerate(self.devices) if d['id']==self.current_output),0)
        if names:self.out_combo.current(idx)
        url=self.lan_info.get('url','') if self.lan_info.get('active') else ''
        if url:
            self.lan_lbl.configure(text=url,fg=GOLD)
            self.lan_copy_btn.configure(state='normal',bg=BUTTON,fg=TEXT,cursor='hand2')
        else:
            self.lan_lbl.configure(text=self.t('lan_idle'),fg=MUTED)
            self.lan_copy_btn.configure(state='disabled',bg='#293039',fg='#919ba3',cursor='arrow')

    def refresh_devices(self):
        if not self.ready:self.r.bell();return
        self.jobs.put(('__refresh_devices__',None))

    def select_output(self):
        if not self.ready:self.r.bell();return
        idx=self.out_combo.current()
        if 0<=idx<len(self.devices):
            d=self.devices[idx]
            self.jobs.put(('__set_output__',dict(mode=d['mode'],device_id=d['device_id'])))

    def copy_lan_url(self):
        url=self.lan_info.get('url','') if self.lan_info.get('active') else ''
        if not url:return
        self.r.clipboard_clear();self.r.clipboard_append(url)
        self.last_status=('info_key','lan_copied');self.render_status()

    def poll(self):
        while not self.done.empty():
            k,msg=self.done.get()
            if k=='ready':self.ready=True
            elif k in ('fatal','loading','need_dir'):self.ready=False
            elif k=='devices':
                self.devices=msg.get('devices',self.devices)
                self.current_output=msg.get('current',self.current_output)
                self.lan_info=msg.get('lan',self.lan_info)
                self.render_devices()
                continue
            elif k=='output_set':
                self.current_output=msg.get('current',self.current_output)
                self.lan_info=msg.get('lan',self.lan_info)
                self.render_devices()
                self.last_status=('ok',self.device_label(next((d for d in self.devices if d['id']==self.current_output),self.devices[0])))
                self.render_status()
                continue
            self.last_status=(k,msg)
            self.render_status()
            if k in ('fatal','error'):
                self.playing=False;self.info_state='error'
                self.info.configure(text=self.t('check_log'))
        self.r.after(60,self.poll)

    def submit(self,msg,*cmds):
        if not self.ready:
            self.r.bell();return False
        self.jobs.put((msg,cmds));return True

    def close(self):
        self.r.withdraw();self.jobs.put(None)
        def wait():
            if self.thread.is_alive():self.r.after(80,wait)
            else:self.r.destroy()
        wait()

    def tab(self,i):
        self.active_tab=i
        if i==1:self.draw(self.page)
        for j,p in enumerate(self.panels):
            p.pack_forget();select(self.tabs[j],i==j)
        self.panels[i].pack(fill='both',expand=True,padx=25)

    def choose(self,civ):
        self.civ=civ
        for b,k in zip(self.cbuttons,CIVS):select(b,k==civ)
        self.now.configure(text=self.civ_name(civ,True))
        if self.playing:self.play()
        else:self.reset()

    def reset(self):
        self.age=1;self.mode='exp';self.info_state='normal'
        self.refresh()

    def config_for(self,age=None):
        return self.audit['civs'][self.civ][str(age or self.age)]

    def blocked(self,n):
        cfg=self.config_for()
        if n in self.audit['empty']:return self.t('blk_empty')
        if n.startswith('mus_playlist_switch / ') and n.split('_')[-1] not in cfg['lists']:
            return self.t('blk_pl')
        layer=LAYEREVENT.get(n,n.split(' / ')[-1] if n.startswith('mus_layers_state / ') else None)
        if layer in LAYERS and layer not in cfg['lists'][str(self.pl)]['layers']:return self.t('blk_layer')
        return ''

    def refresh(self):
        cfg=self.config_for()
        for i,b in enumerate(self.ages,1):availability(b,bool(self.config_for(i)['lists']),self.age==i)
        availability(self.upgrade_btn,self.age<4)
        for i,b in enumerate(self.plbuttons,1):availability(b,str(i) in cfg['lists'],i==self.pl)
        for k,b in zip(LAYERS,self.layers):availability(b,k in cfg['lists'][str(self.pl)]['layers'],self.mode==k)
        if getattr(self,'active_tab',0)==1:self.draw(self.page)
        if self.info_state=='error':
            self.info.configure(text=self.t('check_log'))
        elif self.info_state=='stop_sent':
            self.info.configure(text=self.t('stop_sent'))
        else:
            state_lbl=self.t('playing' if self.playing else 'idle')
            self.info.configure(text=state_lbl+'   ·   '+self.age_name(self.age)+' / '+self.layer_name(self.mode))

    def play(self):
        msg=self.civ_name(self.civ,True)+'   ·   '+self.age_name(1)+' / '+self.layer_name('exp')
        if self.submit(msg,*opening(self.civ,self.volume.get(),self.pl)):
            self.playing=True;self.reset();self.intensity.set(0)
            self.startbtn.configure(text=self.t('restart'))

    def stop(self):
        if self.submit(self.t('stop_all'),STOP):
            self.playing=False;self.reset();self.startbtn.configure(text=self.t('start'))

    def jump_age(self,i):
        if i not in range(1,5):return
        cfg=self.config_for(i)
        if not cfg['lists']:return
        valid_pl=self.pl if str(self.pl) in cfg['lists'] else 1
        valid_mode=self.mode if self.mode in cfg['lists'][str(valid_pl)]['layers'] else 'exp'
        msg=self.civ_name(self.civ,True)+'   ·   '+self.age_name(i)+' / '+self.layer_name(valid_mode)
        if valid_pl!=self.pl:msg+=self.t('reset_pl1')
        if self.submit(msg,*opening(self.civ,self.volume.get(),valid_pl,age=i,layer=valid_mode,intensity=self.intensity.get())):
            self.playing=True;self.age=i;self.pl=valid_pl;self.mode=valid_mode;self.info_state='normal'
            self.startbtn.configure(text=self.t('restart'));self.refresh()

    def setage(self,i,direct=False):
        if i not in range(1,5):return
        cfg=self.config_for(i)
        if not cfg['lists']:return
        cmds=[];msg=self.age_name(i)
        valid=self.pl if str(self.pl) in cfg['lists'] else 1
        if valid!=self.pl:
            cmds.append(param('mus_playlist_select',valid))
            msg+=self.t('reset_pl1')
        cmds.append(state('age_state',f'age_{i}') if direct else event('mus_shared_set_state_age'+str(i)))
        if self.submit(msg,*cmds):
            self.pl=valid;self.age=i;self.info_state='normal';self.refresh()

    def upgrade(self):
        if self.age<4:self.setage(self.age+1)
        else:
            self.last_status=('info_key','max_age');self.render_status()

    def layer(self,k):
        if self.blocked('mus_combat_intensity_state_'+k):return
        if self.submit(self.layer_name(k),event('mus_combat_intensity_state_'+k)):
            self.mode=k;self.info_state='normal';self.refresh()
            if k in ['exp','tens','tens_comb','tens_comb_rare']:
                self.intensity.set(dict(exp=0,tens=2500,tens_comb=4100,tens_comb_rare=8000)[k])

    def playlist(self,i):
        if str(i) not in self.config_for()['lists']:return
        if self.submit(self.t('pl_msg').format(i),param('mus_playlist_select',i)):
            self.pl=i;self.info_state='normal';self.refresh()

    def fire(self,n):
        if self.blocked(n):return
        cmds=[event(n)]
        if n in self.audit.get('stop_gaps',{}) and self.civ in self.audit['stop_gaps'][n]:
            cmds.append(event('mus_core_event_stop_'+self.civ))
        if self.submit(title(n,self.lang),*cmds) and n.startswith('mus_core_event_stop_all'):
            self.playing=False;self.info_state='stop_sent'
            self.startbtn.configure(text=self.t('start'))
            self.info.configure(text=self.t('stop_sent'))

    def library(self):
        p=self.panels[1];f=frame(p,PANEL,padx=15,pady=12);f.pack(fill='x')
        self.kinds=list(KINDS)
        self.filters=[];self.kind=self.kinds[0]
        for k in self.kinds:
            b=button(f,self.t('kinds')[k],partial(self.filter,k));b.pack(side='left',padx=3);self.filters.append(b)
        self.search=tk.StringVar()
        ent=tk.Entry(f,textvariable=self.search,bg=BG,fg=TEXT,insertbackground=GOLD,bd=0,font=(FONT,-15))
        ent.pack(side='right',fill='x',expand=True,ipady=7,padx=6)
        self.search_lbl=label(f,self.t('search'),13,MUTED);self.search_lbl.pack(side='left')
        self.search.trace_add('write',lambda *_:self.draw(0))
        footer=frame(p);footer.pack(side='bottom',fill='x')
        self.next_btn=button(footer,self.t('next'),lambda:self.draw(self.page+1));self.next_btn.pack(side='right')
        self.counter=label(footer,'',14,TEXT);self.counter.pack(side='right',padx=10)
        self.prev_btn=button(footer,self.t('prev'),lambda:self.draw(self.page-1));self.prev_btn.pack(side='right')
        self.lib_hint=label(footer,self.t('lib_hint'),13,MUTED);self.lib_hint.pack(side='left',padx=12)
        self.grid=frame(p,BG);self.grid.pack(fill='both',expand=True,pady=8)
        for i in range(2):self.grid.columnconfigure(i,weight=1,uniform='col')
        for i in range(6):self.grid.rowconfigure(i,weight=1,uniform='row')
        self.filter(self.kind)

    def filter(self,k):
        self.kind=k;self.search.set('')
        for i,b in enumerate(self.filters):select(b,k==self.kinds[i])

    def draw(self,page):
        q=self.search.get().lower().strip()
        data=[e for e in INDEX if e[0]==self.kind and q in ' '.join(e[1:5]).lower()]
        pages=max(1,(len(data)+11)//12);self.page=min(pages-1,max(0,page))
        self.counter.configure(text=self.t('counter').format(len(data),self.page+1,pages))
        for w in self.grid.winfo_children():w.destroy()
        for i,e in enumerate(data[self.page*12:self.page*12+12]):
            kind,zh,en,n,ids,cmd=e
            disp=en if self.lang=='en' else zh
            reason=self.blocked(n)
            cell=frame(self.grid,'#242c35' if reason else PANEL,cursor='arrow' if reason else 'hand2',padx=12,pady=5)
            cell.grid(row=i//2,column=i%2,sticky='nsew',padx=4,pady=4)
            cell.grid_propagate(False);cell.pack_propagate(False)
            label(cell,('NA   ·   ' if reason else '›  ')+disp,14,MUTED if reason else GOLD,True).pack(fill='x')
            label(cell,n,12,MUTED if reason else TEXT).pack(fill='x')
            label(cell,ids,11,MUTED).pack(fill='x')
            for w in [cell]+cell.winfo_children():
                if not reason:w.bind('<Button-1>',lambda _,x=e:self.trigger(x))
                w.bind('<Enter>',lambda _,x=e,why=reason:self.status.configure(text=(why+'   ·   ' if why else '')+x[3]+'   ·   '+x[4],fg=TEXT))

    def trigger(self,e):
        kind,zh,en,n,ids,cmd=e
        if self.blocked(n):return
        if n in AGEEVENT:return self.setage(AGEEVENT[n])
        if n.startswith('age_state / age_') and n[-1] in '1234':return self.setage(int(n[-1]),True)
        if n.startswith('mus_playlist_switch / '):return self.playlist(int(n.split('_')[-1]))
        if n.startswith('mus_core_event_stop_all'):return self.fire(n)
        if cmd is None:
            v=simpledialog.askfloat(self.t('rtpc_title'),n+'   ·   '+ids,parent=self.r)
            if v is None or not math.isfinite(v):return
            if n=='mus_playlist_select':
                if not float(v).is_integer() or str(int(v)) not in self.config_for()['lists']:
                    self.last_status=('warn_key','bad_pl');self.render_status();return
                return self.playlist(int(v))
            cmd=param(n,v)
        if n.startswith('mus_core_event_play_') and n[20:] in CIVS:
            running=self.playing;self.choose(n[20:])
            if not running:self.play()
            return
        if self.submit(n,cmd):
            if n in LAYEREVENT:self.mode=LAYEREVENT[n];self.refresh()
            if n.startswith('mus_core_event_stop_'):
                self.playing=False;self.startbtn.configure(text=self.t('start'));self.refresh()
            if kind=='states':
                g,v=n.split(' / ')
                if g=='age_state' and v in ('age_1','age_2','age_3','age_4'):self.age=int(v[-1])
                if g=='mus_layers_state' and v in LAYERS:self.mode=v
                self.refresh()

if __name__=='__main__':
    ctypes.windll.user32.SetProcessDPIAware()
    root=tk.Tk();app=App(root);root.mainloop()
