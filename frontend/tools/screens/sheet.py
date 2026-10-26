"""Light and dark screenshots of each page side by side: python sheet.py <shots dir> <out dir>."""
import sys, glob, os
from PIL import Image
src, dst = sys.argv[1], sys.argv[2]
os.makedirs(dst, exist_ok=True)
names = sorted({os.path.basename(p).split('--')[0] for p in glob.glob(f'{src}/*.png')})
for n in names:
    for size in ('phone', 'desk'):
        ims = [Image.open(f'{src}/{n}--{size}-{s}.png').convert('RGB') for s in ('light', 'dark')]
        if size == 'desk':
            ims = [im.resize((im.width // 2, im.height // 2)) for im in ims]
        h = max(im.height for im in ims); w = sum(im.width for im in ims) + 20
        sheet = Image.new('RGB', (w, h), (255, 0, 255))
        x = 0
        for im in ims:
            sheet.paste(im, (x, 0)); x += im.width + 20
        sheet.save(f'{dst}/{n}--{size}.png')
