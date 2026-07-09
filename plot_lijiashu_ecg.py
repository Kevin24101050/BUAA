import os
from pathlib import Path

OUT_DIR = Path(r"C:\Users\Lenovo\Documents\BUAA\outputs\lijiashu_ecg")
OUT_DIR.mkdir(parents=True, exist_ok=True)
os.environ["MPLCONFIGDIR"] = str(OUT_DIR / ".matplotlib")

import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt


SOURCE = OUT_DIR / "LIJIASHU.csv"


def read_text_with_fallback(path: Path) -> str:
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return path.read_text(encoding=encoding)
        except UnicodeDecodeError:
            continue
    return path.read_text(encoding="utf-8-sig", errors="replace")


def read_metadata(path: Path) -> dict[str, str]:
    lines = read_text_with_fallback(path).splitlines()
    return {
        "date": lines[2].split(",")[0].strip(),
        "time": lines[4].split(",")[0].strip(),
        "fs": lines[6].split(",")[0].strip(),
    }


meta = read_metadata(SOURCE)
fs = float(meta["fs"])
df = pd.read_csv(SOURCE, skiprows=7, encoding="gb18030")
df = df.apply(pd.to_numeric, errors="coerce").dropna(how="all")

time_s = np.arange(len(df)) / fs

plt.rcParams.update(
    {
        "font.family": "Arial",
        "font.size": 7,
        "axes.linewidth": 0.6,
        "xtick.major.width": 0.6,
        "ytick.major.width": 0.6,
        "xtick.major.size": 3,
        "ytick.major.size": 3,
        "pdf.fonttype": 42,
        "ps.fonttype": 42,
        "svg.fonttype": "none",
    }
)

colors = ["#1f77b4", "#d62728", "#2ca02c", "#9467bd", "#ff7f0e"]
fig, axes = plt.subplots(
    len(df.columns),
    1,
    figsize=(7.2, 5.2),
    sharex=True,
    constrained_layout=True,
)

for i, (ax, col, color) in enumerate(zip(axes, df.columns, colors), start=1):
    y = df[col].to_numpy()
    ax.plot(time_s, y, color=color, lw=0.55)
    ax.set_ylabel(f"Ch. {i}", rotation=0, ha="right", va="center", labelpad=18)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.grid(True, axis="x", color="#d9d9d9", linewidth=0.35, alpha=0.7)
    ax.margins(x=0)

axes[-1].set_xlabel("Time (s)")
fig.supylabel("Amplitude", x=0.012, fontsize=8)
fig.suptitle(
    f"ECG recording, {meta['date']} {meta['time']} ({int(fs)} Hz)",
    x=0.01,
    y=1.012,
    ha="left",
    fontsize=9,
    fontweight="bold",
)

png_path = OUT_DIR / "LIJIASHU_ECG_nature_style.png"
svg_path = OUT_DIR / "LIJIASHU_ECG_nature_style.svg"
fig.savefig(png_path, dpi=300, bbox_inches="tight")
fig.savefig(svg_path, bbox_inches="tight")
plt.close(fig)

summary = df.describe().T[["mean", "std", "min", "max"]]
summary.to_csv(OUT_DIR / "LIJIASHU_ECG_summary.csv", encoding="utf-8-sig")

print(f"rows={len(df)}")
print(f"duration_s={time_s[-1]:.3f}")
print(f"png={png_path}")
print(f"svg={svg_path}")


