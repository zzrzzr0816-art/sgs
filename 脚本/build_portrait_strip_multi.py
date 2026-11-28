import sys, shutil
from collections import Counter
from pathlib import Path
import numpy as np, cv2
from PIL import Image
sys.path.insert(0, r"D:\sgs")
from 屏幕桥接 import portrait_names as pn

PROFILE = Path(pn.__file__).parent / "profiles" / "wechat_431"
BANK = PROFILE / "portrait_name_strips.npz"
FRAMES = Path(r"D:\sgs\对局记录\实机识屏_20261128_142223\frames")

def build(name, role, frame_nums):
    strips = []
    for n in frame_nums:
        p = FRAMES / f"frame-{n:06d}.png"
        if not p.exists():
            continue
        img = np.array(Image.open(p).convert("RGB"))[:, :, ::-1].copy()
        box = pn._roi_box(role, img.shape)
        roi = img[box[1]:box[3], box[0]:box[2]]
        bar, spans = pn.PortraitReader()._pick_bar(role, roi, (box[0], box[1]))
        if bar is None:
            continue
        l, r, t, b = bar
        ink = pn._ink(roi[max(0,t):b, max(0,l):r])
        mask = ink > 110
        cols = np.nonzero(mask.any(axis=0))[0]; rows = np.nonzero(mask.any(axis=1))[0]
        if cols.size == 0 or rows.size == 0:
            continue
        strips.append(ink[rows[0]:rows[-1]+1, cols[0]:cols[-1]+1])
    if not strips:
        print(name, "no strips"); return None
    common = Counter(s.shape for s in strips).most_common(1)[0][0]
    same = [s for s in strips if s.shape == common]
    strip = np.median(np.stack(same), axis=0).astype(np.uint8)
    print(name, "strip", strip.shape, "mean", round(float(strip.mean()),1), "frames", len(same))
    return strip

new_items = {}
zhaoyun = build("赵云", "LEFT", list(range(1700, 1780, 5)))
pangde = build("庞德", "RIGHT", list(range(1700, 1780, 5)))
for name, strip in (("赵云", zhaoyun), ("庞德", pangde), ("极孔融", None)):
    if strip is not None:
        new_items[name] = strip
if new_items:
    with np.load(BANK, allow_pickle=False) as bank:
        data = {name: bank[name] for name in bank.files}
    data.update(new_items)
    np.savez_compressed(BANK, **data)
    print("bank keys", len(data), "added", list(new_items))
