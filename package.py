from PIL import Image,ImageDraw
from pathlib import Path
import subprocess,sys
root=Path(__file__).resolve().parent
img=Image.new('RGBA',(256,256),(0,0,0,0))
draw=ImageDraw.Draw(img)
draw.rounded_rectangle((5,5,251,251),48,'#0e1824','#e6bd78',6)
draw.polygon([(39,80),(80,111),(128,48),(176,111),(217,80),(193,173),(63,173)],fill='#e6bd78')
draw.rounded_rectangle((64,183,192,195),5,'#e6bd78')
for i,h in enumerate([21,40,62,40,21]):
    x=87+18*i
    draw.rounded_rectangle((x,165-h,x+9,165),4,'#0e1824')
img.save(root/'companion.ico',sizes=[(i,i) for i in (16,24,32,48,64,128,256)])
subprocess.run([sys.executable,'-m','PyInstaller','--noconfirm','--onefile','--windowed',
    '--name','帝国乐章','--icon',str(root/'companion.ico'),'--distpath',str(root),
    '--workpath','build/package','--specpath','build','companion.py'],cwd=root,check=True)
