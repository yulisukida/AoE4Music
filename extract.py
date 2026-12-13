from pathlib import Path
import hashlib, shutil, sys

def find_cardinal_dir() -> Path:
    if len(sys.argv) > 1:
        p = Path(sys.argv[1])
        if p.exists():
            return p
        raise FileNotFoundError(f"Specified path does not exist: {p}")
    candidates = [
        Path(rf"{drive}:\SteamLibrary\steamapps\common\Age of Empires IV\cardinal")
        for drive in ("C", "D", "E", "F", "G")
    ] + [
        Path(r"C:\Program Files (x86)\Steam\steamapps\common\Age of Empires IV\cardinal"),
        Path(r"C:\Program Files\Steam\steamapps\common\Age of Empires IV\cardinal"),
    ]
    for c in candidates:
        if c.exists():
            return c
    raise FileNotFoundError(
        "Could not find 'Age of Empires IV\\cardinal'. Pass the path as an argument: python extract.py <path-to-cardinal>"
    )

source = find_cardinal_dir()
root = Path(__file__).resolve().parent
def digest(f):
    with f.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()
with (root/'manifest.sha256').open('w',encoding='utf8') as out:
    for d in sorted(source.glob('audio*')):
        count=size=0
        for f in sorted(d.rglob('*')):
            if f.suffix.lower() not in ('.bnk','.wem','.xml','.txt'): continue
            dest=root/'assets'/f.relative_to(source)
            dest.parent.mkdir(parents=True,exist_ok=True)
            if not dest.exists(): shutil.copyfile(f,dest)
            sha=digest(f)
            if sha!=digest(dest): raise ValueError(dest)
            print(sha,'',dest.relative_to(root).as_posix(),file=out)
            count+=1
            size+=dest.stat().st_size
        print(d,count,size,flush=True)
