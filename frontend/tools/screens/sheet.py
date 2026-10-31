"""Light and dark screenshots of each page side by side: python sheet.py <shots dir> <out dir>.

Shots taken with --lang (names ending in -fr or -en) get one sheet per language.
"""
import glob
import os
import re
import sys

from PIL import Image

src, dst = sys.argv[1], sys.argv[2]
os.makedirs(dst, exist_ok=True)
# name--size-scheme[-lang].png
SHOT = re.compile(r'^(?P<name>.+)--(?P<size>phone|desk)-(?P<scheme>light|dark)(?P<lang>-fr|-en)?\.png$')
groups = set()
for path in glob.glob(f'{src}/*.png'):
    m = SHOT.match(os.path.basename(path))
    if m:
        groups.add((m['name'], m['size'], m['lang'] or ''))
for name, size, lang in sorted(groups):
    ims = [Image.open(f'{src}/{name}--{size}-{s}{lang}.png').convert('RGB') for s in ('light', 'dark')]
    if size == 'desk':
        ims = [im.resize((im.width // 2, im.height // 2)) for im in ims]
    h = max(im.height for im in ims)
    w = sum(im.width for im in ims) + 20
    sheet = Image.new('RGB', (w, h), (255, 0, 255))
    x = 0
    for im in ims:
        sheet.paste(im, (x, 0))
        x += im.width + 20
    sheet.save(f'{dst}/{name}--{size}{lang}.png')
