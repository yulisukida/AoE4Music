"""Static checks for the local Windows v150 banks. Run with Python 3.12."""
from pathlib import Path
import collections, json, struct
import xml.etree.ElementTree as ET

root = Path(__file__).resolve().parent
assets = root / 'assets'
if not __debug__:
    raise RuntimeError('Run without -O to enable all validation')

def u(buf, off=0):
    return struct.unpack_from('<I', buf, off)[0]

def hirc(path):
    raw = path.read_bytes()
    p = 0
    objects = {}
    while p < len(raw):
        tag, size = struct.unpack_from('<4sI', raw, p)
        p += 8
        end = p + size
        if tag == b'HIRC':
            pos = p + 4
            for _ in range(u(raw,p)):
                kind, length, oid = struct.unpack_from('<BII', raw, pos)
                assert length >= 4
                objects[kind,oid] = raw[pos+9:pos+5+length]
                pos += 5 + length
            assert pos == end
        p = end
    assert p == len(raw) and objects
    return objects

def named(elem):
    return {item.attrib['Name']:int(item.attrib['Id']) for item in elem}

def track_index(d,xml,structures):
    bank = assets/'audio/card_streaming_00.bnk'
    raw = bank.read_bytes()
    pos = 0
    while pos<len(raw):
        tag,size = struct.unpack_from('<4sI',raw,pos)
        pos += 8
        if tag==b'DIDX':
            entries={i:(off,length) for i,off,length in struct.iter_unpack('<III',raw[pos:pos+size])}
        if tag==b'DATA':
            data=raw[pos:pos+size]
        pos+=size
    names={int(x.get('Id')):x.findtext('ShortName') for x in xml.iter('File')}
    tracks=collections.defaultdict(list)
    for (kind,oid),buf in structures.items():
        if kind!=11:
            continue
        # v150 Music Track: flags, source count, 14-byte codec source records.
        for off in range(5,5+14*u(buf,1),14):
            codec,mode,mid=struct.unpack_from('<IBI',buf,off)
            assert codec in (0x40001,0x10001) and mode in (0,1,2)
            tracks[mid].append(oid)
    index={}
    embedded=0
    for mid,refs in sorted(tracks.items()):
        item=index[mid]=dict(name=names[mid],track_ids=refs)
        media=d/'Media'/f'{mid}.wem'
        if media.exists():
            with media.open('rb') as stream:
                assert stream.read(4)==b'RIFF',media
            item['path']=media.relative_to(assets).as_posix()
        else:
            offset,length=entries[mid]
            assert offset+length<=len(data) and data[offset:offset+4]==b'RIFF'
            item.update(bank=bank.relative_to(assets).as_posix(),data_offset=offset,length=length)
            embedded+=1
    (root/f'tracks_{d.name}.json').write_text(json.dumps(index,indent=2),encoding='utf8')
    return dict(unique_media=len(index),embedded=embedded,loose=len(index)-embedded)

def examine(d, xml):
    ev = hirc(d/'card_events_00.bnk')
    structures = hirc(d/'card_structures_00.bnk')
    hirc(d/'Init.bnk')
    groups = {}
    for item in xml.iter('StateGroup'):
        name = item.get('Name')
        if name in ('mus_layers_state','age_state','mus_loop_end_state','is_music_playing'):
            rec = dict(id=int(item.get('Id')), states=named(item.iter('State')))
            assert groups.setdefault(name,rec) == rec
    assert len(groups)==4
    events = {}
    for item in xml.iter('Event'):
        name = item.get('Name')
        if not (name in ('mus_core_event_play_english','mus_core_event_stop_english') or
                name.startswith(('mus_shared_set_state_age','mus_core_event_wonder_trans_',
                                 'mus_combat_intensity_state_'))):
            continue
        eid = int(item.get('Id'))
        data = ev[4,eid]
        assert len(data)==1+data[0]*4
        actions = []
        expected = sorted((int(x.get('GroupId')),int(x.get('Id'))) for x in item.iter('ActionSetStateEntry'))
        actual = []
        for pos in range(1,len(data),4):
            aid = u(data,pos)
            body = ev[3,aid]
            action = dict(action_id=aid,opcode=body[:2].hex())
            if body[:2]==b'\x04\x12':
                gid,sid = struct.unpack_from('<II',body,len(body)-8)
                assert sid==u(body,2)
                group = next(k for k,g in groups.items() if g['id']==gid)
                state = next(k for k,v in groups[group]['states'].items() if v==sid)
                actual.append((gid,sid))
                action.update(type='SetState',group=group,group_id=gid,state=state,state_id=sid)
            elif body[:2]==b'\x03\x21':
                posted = next(x for x in item.iter('ActionPostEventEntry') if int(x.get('Id'))==u(body,2))
                assert (4,u(body,2)) in ev
                action.update(type='PostEvent',event_id=u(body,2),name=posted.get('Name'))
            else:
                target = u(body,2)
                assert (12,target) in structures
                action.update(type={4:'Play',1:'Stop'}[body[1]],music_switch_container_id=target)
            actions.append(action)
        assert sorted(actual)==expected, name
        events[name]=dict(id=eid,actions=actions)
    play = events['mus_core_event_play_english']
    stop = events['mus_core_event_stop_english']
    target = next(x['music_switch_container_id'] for x in play['actions'] if x['type']=='Play')
    assert any(x.get('music_switch_container_id')==target and x['type']=='Stop' for x in stop['actions'])
    for group in ('mus_layers_state','age_state'):
        used = {x['state'] for e in events.values() for x in e['actions'] if x.get('group')==group}
        expected_states=set(groups[group]['states'])-{'None'}
        if group=='mus_layers_state' and d.name=='audiolow':
            expected_states={'exp','comb'}
        assert used==expected_states
    rtpc = named(xml.iter('GameParameter'))['music_combat_intensity']
    notes = {}
    for line in (d/'card_structures_00.txt').read_text('utf-8-sig').splitlines():
        fields = line.split('\t')
        if len(fields)>6 and fields[3]=='mus_layers_state' and fields[1].isdigit():
            assert groups['mus_layers_state']['states'][fields[2]]==int(fields[1])
            notes[fields[2]]=fields[6].strip()
        if len(fields)>6 and fields[2]=='music_combat_intensity':
            assert int(fields[1])==rtpc
            rtpc_note=fields[6].strip()
    assert notes['exp'] and notes['tens_comb']
    return dict(civilization='English',play_event_id=play['id'],stop_event_id=stop['id'],
                state_groups=groups,layer_notes=notes,events=events,
                rtpc=dict(name='music_combat_intensity',id=rtpc,note=rtpc_note,
                          game_thresholds=None)),dict(collections.Counter(t for t,i in structures)),track_index(d,xml,structures)

def main():
    inventory = {}
    versions = set()
    result = None
    for folder in ('audio','audiohigh','audiomedium','audiolow'):
        d = assets/folder
        xml = ET.parse(d/'SoundbanksInfo.xml')
        version = ET.parse(d/'PlatformInfo.xml').find('Platform').attrib['Generator']
        versions.add(version)
        assert xml.getroot().get('SoundBankVersion')=='150'
        banks = list(d.rglob('*.bnk'))
        assert banks
        for f in banks:
            with f.open('rb') as stream:
                header = stream.read(12)
            assert header[:4]==b'BKHD' and u(header,8)==150,f
        music = {x.findtext('Path') for x in xml.iter('File') if x.get('Streaming')=='true'
                 and x.findtext('ShortName','').lower().startswith('music')}
        files = {p.relative_to(d).as_posix() for p in d.rglob('*.wem')}
        assert music and music<=files, (folder,len(music-files))
        info = inventory[folder] = dict(bnk=len(banks),wem=len(files),music_streams=len(music))
        if folder!='audio':
            data,counts,info['music_tracks'] = examine(d,xml)
            info['structure_hirc_counts']=counts
            if result is None:
                result = data
            if folder=='audiolow':
                assert data['state_groups']==result['state_groups']
                assert data['rtpc']['id']==result['rtpc']['id']
                assert named_ids(data)==named_ids(result)
                result['audiolow_event_overrides']={n:e for n,e in data['events'].items()
                                                    if e!=result['events'][n]}
            else:
                assert result==data,folder
        print(folder,info)
    assert versions=={ET.parse(assets/'audiohigh/ProjectInfo.xml').find('Project').get('Generator')}
    result.update(bank_version=150,wwise_generator=versions.pop(),inventory=inventory,
                  primary_quality='audiohigh',matching_events=['audiomedium'],
                  evidence=['PlatformInfo.xml','ProjectInfo.xml','SoundbanksInfo.xml',
                            'card_structures_00.txt','card_events_00.bnk HIRC','card_structures_00.bnk HIRC'])
    (root/'music_map.json').write_text(json.dumps(result,indent=2,ensure_ascii=False)+'\n',encoding='utf8')

def named_ids(data):
    return {name:event['id'] for name,event in data['events'].items()}

if __name__=='__main__':
    main()
