import os
import sys
from PIL import Image
import easyocr

sys.stdout.reconfigure(encoding='utf-8')
reader = easyocr.Reader(['en'])

macrob_base = r"V:\nicetohave\macrob"
for root, dirs, files in os.walk(macrob_base):
    for f in sorted(files):
        if f.endswith('.png') and (f.startswith('Screenshot') or f.startswith('bs')):
            p = os.path.join(root, f)
            rel = os.path.relpath(p, macrob_base)
            try:
                im = Image.open(p)
                w, h = im.size
                crop_im = im.crop((0, 0, w, min(h, 300)))
                temp_crop = os.path.join(r"u:\PythonN\scratch", "temp_crop.png")
                crop_im.save(temp_crop)
                res = reader.readtext(temp_crop)
                texts = [r[1] for r in res if len(r[1].strip()) > 2]
                title = " _ ".join(texts[:5])
                print(f"{rel} ===> {title}")
            except Exception as e:
                print(f"{rel} ===> ERROR: {e}")
