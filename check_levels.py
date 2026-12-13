"""Check the Wwise output buffers logged during --measure."""
from pathlib import Path
import csv, math, re
root=Path(__file__).parent
log=(root/'ignition.log').read_text()
start=int(re.search(r'ms=(\d+) op=0 .* playing=[1-9]',log)[1])
switch=int(re.findall(r'ms=(\d+) op=1 ',log)[-1])
stop=int(re.search(r'ms=(\d+) op=3 ',log)[1])
with (root/'levels.csv').open() as f:
    rows=[(int(r['ms']),float(r['rms'])) for r in csv.DictReader(f)]
print('Combat after', (switch-start)/1000,'s')
for name,a,b in [('explore',start,switch),('transition',switch-1500,switch+2500),('combat',switch,stop)]:
    vals=[(t,r) for t,r in rows if a<=t<b and math.isfinite(r) and r>1e-6]
    if not vals: raise RuntimeError(name+' silent or missing')
    times=[a]+[t for t,r in vals]+[b]
    print(name,len(vals),'active buffers, peak RMS',max(r for t,r in vals),
          'max interval between active buffers (ms)',max(y-x for x,y in zip(times,times[1:])))
