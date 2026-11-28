# -*- coding: utf-8 -*-
import os, json

ROOT = r"D:\sgs\wujiang"
IMG_EXT = (".jpg", ".jpeg", ".png")

SHARDS = {
    "A_一将":        ("一将", ["将1", "将2", "将3", "将4", "将5"]),
    "B_万象上":      ("万象", ["乾", "兑", "坎", "坤"]),
    "C_万象下":      ("万象", ["巽", "离", "艮", "震"]),
    "D_界限":        ("界限", ["将1界", "将2界", "将3界", "将4界", "山界", "林界", "标界", "火界", "风界"]),
    "E_神话":        ("神话", ["山", "林", "火", "神", "阴", "雷", "风"]),
    "F_限定非谋":    ("限定", ["SP", "始", "杰", "玄", "竹"]),
    "G_限定谋":      ("限定", ["谋"]),
}

def build_units(series, sub):
    subdir = os.path.join(ROOT, series, sub)
    units = []
    for f in sorted(os.listdir(subdir)):
        p = os.path.join(subdir, f)
        if os.path.isfile(p) and f.lower().endswith(IMG_EXT):
            units.append({"name": os.path.splitext(f)[0], "sub": sub,
                          "images": [p], "source": "direct"})
    for g in sorted(os.listdir(subdir)):
        gdir = os.path.join(subdir, g)
        if os.path.isdir(gdir):
            imgs = []
            for r, _, files in os.walk(gdir):
                for f in sorted(files):
                    if f.lower().endswith(IMG_EXT):
                        imgs.append(os.path.join(r, f))
            units.append({"name": g, "sub": sub, "images": sorted(imgs), "source": "folder"})
    return units

os.makedirs(r"D:\sgs\OCR工作区\shards", exist_ok=True)
grand_u = grand_i = 0
for shard, (series, subs) in SHARDS.items():
    data = {"series": series, "subs": subs, "units": []}
    for sub in subs:
        for u in build_units(series, sub):
            data["units"].append(u)
    nu = len(data["units"]); ni = sum(len(u["images"]) for u in data["units"])
    grand_u += nu; grand_i += ni
    with open(rf"D:\sgs\OCR工作区\shards\{shard}.json", "w", encoding="utf-8") as fp:
        json.dump(data, fp, ensure_ascii=False, indent=1)
    print(f"{shard}: {series}/{','.join(subs)}  武将 {nu}  图片 {ni}")
print("合计 武将", grand_u, "图片", grand_i)
