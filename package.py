from PIL import Image, ImageDraw
from pathlib import Path
import os, subprocess, sys

root = Path(__file__).resolve().parent
wrapper = root / os.environ.get('IMPERIAL_OPUS_BUILD','build/v2') / 'Release/wwise_wrapper.exe'
if not wrapper.exists():
    raise FileNotFoundError(f'Missing {wrapper}. Build the C++ engine first via build.ps1.')

img = Image.new('RGBA', (256, 256), (0, 0, 0, 0))
draw = ImageDraw.Draw(img)
draw.rounded_rectangle((5, 5, 251, 251), 48, '#0e1824', '#e6bd78', 6)
draw.polygon([(39, 80), (80, 111), (128, 48), (176, 111), (217, 80), (193, 173), (63, 173)], fill='#e6bd78')
draw.rounded_rectangle((64, 183, 192, 195), 5, '#e6bd78')
for i, h in enumerate([21, 40, 62, 40, 21]):
    x = 87 + 18 * i
    draw.rounded_rectangle((x, 165 - h, x + 9, 165), 4, '#0e1824')
img.save(root / 'companion.ico', sizes=[(i, i) for i in (16, 24, 32, 48, 64, 128, 256)])

cmd = [
    sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean', '--onefile', '--windowed',
    '--name', 'ImperialOpus',
    '--icon', str(root / 'companion.ico'),
    '--distpath', str(root / 'dist'),
    '--workpath', 'build/package',
    '--specpath', 'build',
    '--add-data', f"{root / 'audio_catalog.json'};.",
    '--add-data', f"{root / 'availability.json'};.",
    '--add-data', f"{root / 'companion.ico'};.",
    '--add-binary', f"{wrapper};.",
]
msvcp = Path(r'C:\Windows\System32\msvcp140.dll')
if msvcp.exists():
    cmd.extend(['--add-binary', f'{msvcp};.'])
cmd.append('companion.py')

subprocess.run(cmd, cwd=root, check=True)
