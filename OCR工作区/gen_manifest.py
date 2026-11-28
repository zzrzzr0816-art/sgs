# -*- coding: utf-8 -*-
import os, json

ROOT = r"D:\sgs\wujiang"
SERIES = ["一将", "万象", "界限", "神话", "限定"]
IMG_EXT = (".jpg", ".jpeg", ".png")

manifest = {}
total_units = 0
total_imgs = 0
for s in SERIES:
    sroot = os.path.join(ROOT, s)
    manifest[s] = {}
    for sub in sorted(os.listdir(sroot)):
        subdir = os.path.join(sroot, sub)
        if not os.path.isdir(subdir):
            continue
        units = []
        # direct image files => each is its own unit, name pending OCR (folder gives no name)
        for f in sorted(os.listdir(subdir)):
            p = os.path.join(subdir, f)
            if os.path.isfile(p) and f.lower().endswith(IMG_EXT):
                units.append({"name": None, "dir": subdir, "images": [p], "source": "direct"})
        # general subfolders
        for g in sorted(os.listdir(subdir)):
            gdir = os.path.join(subdir, g)
            if os.path.isdir(gdir):
                imgs = []
                for root, _, files in os.walk(gdir):
                    for f in sorted(files):
                        if f.lower().endswith(IMG_EXT):
                            imgs.append(os.path.join(root, f))
                units.append({"name": g, "dir": gdir, "images": sorted(imgs), "source": "folder"})
        manifest[s][sub] = units
        total_units += len(units)
        total_imgs += sum(len(u["images"]) for u in units)

out = r"D:\sgs\OCR工作区\manifest.json"
os.makedirs(os.path.dirname(out), exist_ok=True)
with open(out, "w", encoding="utf-8") as fp:
    json.dump(manifest, fp, ensure_ascii=False, indent=1)

# print summary
for s in SERIES:
    n_units = sum(len(u) for u in manifest[s].values())
    n_imgs = sum(len(x["images"]) for u in manifest[s].values() for x in u)
    print(f"{s}: 武将单元 {n_units}, 图片 {n_imgs}")
print("总计 武将单元", total_units, "图片", total_imgs)
print("manifest ->", out)
