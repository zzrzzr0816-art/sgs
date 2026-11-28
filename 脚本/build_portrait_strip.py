import sys, shutil
from pathlib import Path
import numpy as np, cv2
from PIL import Image
sys.path.insert(0, r"D:\sgs")
from 屏幕桥接 import portrait_names as pn

PROFILE = Path(pn.__file__).parent / "profiles" / "wechat_431"
BANK = PROFILE / "portrait_name_strips.npz"
FRAMES = Path(r"D:\sgs\对局记录\实机识屏_20261128_142223\frames")

def native_strip(n, role="SELF"):
    img = np.array(Image.open(FRAMES / f"frame-{n:06d}.png").convert("RGB"))[:, :, ::-1].copy()
    box = pn._roi_box(role, img.shape)
    roi = img[box[1]:box[3], box[0]:box[2]]
    reader = pn.PortraitReader()
    bar, spans = reader._pick_bar(role, roi, (box[0], box[1]))
    if bar is None:
        return None, None
    l, r, t, b = bar
    ink = pn._ink(roi[max(0,t):b, max(0,l):r])
    mask = ink > 110
    cols = np.nonzero(mask.any(axis=0))[0]; rows = np.nonzero(mask.any(axis=1))[0]
    if cols.size == 0 or rows.size == 0:
        return None, None
    return ink[rows[0]:rows[-1]+1, cols[0]:cols[-1]+1], bar

strips = []
for n in (1735, 1736, 1737, 1738, 1739, 1740, 1741):
    s, bar = native_strip(n)
    if s is not None:
        strips.append(s); print(n, s.shape, bar, "mean", round(float(s.mean()),1))
from collections import Counter
shape_counts = Counter(s.shape for s in strips)
common_shape = shape_counts.most_common(1)[0][0]
same = [s for s in strips if s.shape == common_shape]
strip = np.median(np.stack(same), axis=0).astype(np.uint8)
print("native strip", strip.shape, "mean", round(float(strip.mean()),1))
shutil.copy(BANK, BANK.with_suffix(".backup3.npz"))
with np.load(BANK, allow_pickle=False) as bank:
    data = {name: bank[name] for name in bank.files}
data["极孔融"] = strip
np.savez_compressed(BANK, **data)
print("saved, keys", len(data))
# 立即在同帧验证
sys.modules.pop("屏幕桥接.portrait_names", None)
from 屏幕桥接 import portrait_names as pn2
bank2 = pn2._strips()
img = np.array(Image.open(FRAMES / "frame-001735.png").convert("RGB"))[:, :, ::-1].copy()
box = pn2._roi_box("SELF", img.shape)
roi = img[box[1]:box[3], box[0]:box[2]]
ink = pn2._ink(roi)
s = cv2.matchTemplate(ink, bank2["极孔融"], cv2.TM_CCOEFF_NORMED)
print("same-frame 极孔融 score:", float(s.max()))
