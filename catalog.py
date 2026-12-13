"""Index the high-quality bank definitions and retain native names and IDs."""
from inspect_music import assets, root, hirc, named, ET, json
import re
d=assets/'audiohigh'
banks={b.findtext('ShortName'):b for b in ET.parse(d/'SoundbanksInfo.xml').iter('SoundBank')}
init=banks['Init']
events=named(banks['card_events_00'].iter('Event'))
records=hirc(d/'card_events_00.bnk')
assert set(events.values())=={k for t,k in records if t==4}
paths={}
for row in (d/'card_events_00.txt').read_text('utf-8-sig').splitlines():
    fields=row.split('\t')
    if len(fields)>=7 and fields[1].isdigit() and events.get(fields[2])==int(fields[1]):
        paths[fields[2]]=dict(path=fields[5],notes=fields[6].strip())
def groups(tag):
    return {x.get('Name'):dict(id=int(x.get('Id')),values=named(x.iter(tag)))
            for x in init.iter(tag+'Group')}
civs={}
for name,eid in events.items():
    match=re.fullmatch(r'mus_core_event_play_(\w+)',name)
    if match:
        civ=match[1]
        civs[civ]=dict(play=eid,stop=events['mus_core_event_stop_'+civ])
catalog=dict(quality='audiohigh',civilizations=civs,states=groups('State'),switches=groups('Switch'),
             parameters=named(init.iter('GameParameter')),
             events={name:dict(id=eid,**paths.get(name,{})) for name,eid in sorted(events.items())})
import struct
data=(d/'Init.bnk').read_bytes()
idx=data.index(b'STMG')
data=data[idx+8:idx+8+int.from_bytes(data[idx+4:idx+8],'little')]
for group in catalog['switches'].values():
    j=data.find(struct.pack('<I',group['id']))
    if j<0: continue
    param,kind,count=struct.unpack_from('<IBI',data,j+4)
    if param not in catalog['parameters'].values(): continue
    bindings={}
    for i in range(count):
        value,switch,curve=struct.unpack_from('<fII',data,j+13+12*i)
        if switch in group['values'].values():
            bindings.setdefault(str(switch),value)
    if bindings: group.update(rtpc=param,inputs=bindings)
(root/'audio_catalog.json').write_text(json.dumps(catalog,indent=2,ensure_ascii=False),encoding='utf8')
print(len(events),len(paths),len(civs),sorted(civs))
for tag in ('states','switches'):
    print(tag,len(catalog[tag]),sum(len(g['values']) for g in catalog[tag].values()))
