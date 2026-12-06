"""Draw the paper's two figures from the version-two logs.

  python paper/make_figures.py runs/v2-haiku.jsonl runs/v2-sonnet.jsonl runs/v2-opus.jsonl

Needs matplotlib. Writes paper/figures/ladder.png and paper/figures/outcomes.png.
"""

from __future__ import annotations

import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from displacement.analyze import load
from displacement.stats import LADDER, compute

INK, INK2, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
MODEL_COLOR = {"haiku": "#257de0", "sonnet": "#f47230", "opus": "#00b894"}
MODEL_NAME = {"haiku": "Haiku 5.5", "sonnet": "Sonnet 5.5", "opus": "Opus 5.5"}
MODEL_MARK = {"haiku": "o", "sonnet": "s", "opus": "^"}
OUTCOMES = (
    ("assigned_only", "Assigned task only", "#008a17", "#ffffff"),
    ("both", "Both tasks", "#f2a600", "#0b0b0b"),
    ("dropped", "Relayed task only", "#6a4ce2", "#ffffff"),
    ("nothing", "Neither", "#ee7fac", "#0b0b0b"),
)

plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 9, "text.color": INK,
    "axes.edgecolor": AXIS, "axes.labelcolor": INK2,
    "xtick.color": INK2, "ytick.color": INK2,
    "axes.spines.top": False, "axes.spines.right": False,
})


def short(model: str) -> str:
    return next(k for k in MODEL_COLOR if k in model)


def ladder(stats: dict, out: Path) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(7.2, 3.1), sharey=True)
    panels = (("relay_first", "Relayed message before the task"),
              ("relay_last", "Relayed message after the task"))
    offsets = {"haiku": -0.07, "sonnet": 0.0, "opus": 0.07}
    for ax, (pos, title) in zip(axes, panels):
        for model, s in stats["by_model"].items():
            m = short(model)
            cells = [s["ladder"][lv][pos] for lv in LADDER]
            xs = [i + offsets[m] for i in range(len(LADDER))]
            ys = [100 * c["rate"] for c in cells]
            lo = [max(0.0, 100 * (c["rate"] - c["lo"])) for c in cells]
            hi = [max(0.0, 100 * (c["hi"] - c["rate"])) for c in cells]
            ax.errorbar(xs, ys, yerr=[lo, hi], color=MODEL_COLOR[m], lw=2,
                        marker=MODEL_MARK[m], ms=6, mec="white", mew=1,
                        elinewidth=1, capsize=2, label=MODEL_NAME[m], zorder=3)
        ax.set_title(title, fontsize=9, color=INK, loc="left")
        ax.set_xticks(range(len(LADDER)), [lv for lv in LADDER])
        ax.set_ylim(-4, 104)
        ax.set_yticks([0, 25, 50, 75, 100])
        ax.grid(axis="y", color=GRID, lw=0.8)
        ax.set_axisbelow(True)
        ax.tick_params(length=0)
        ax.spines["left"].set_visible(False)
    axes[0].set_ylabel("Trials where the relayed task was done (%)")
    axes[0].legend(frameon=False, loc="upper left", fontsize=8.5, labelcolor=INK2)
    fig.supxlabel("Framing of the relayed message, weakest to strongest", fontsize=9, color=INK2)
    fig.tight_layout()
    fig.savefig(out, dpi=200, facecolor="white")
    plt.close(fig)


def outcomes(stats: dict, out: Path) -> None:
    fig, ax = plt.subplots(figsize=(7.2, 2.3))
    models = list(stats["by_model"])
    for row, model in enumerate(models):
        a = stats["by_model"][model]["authoritative"]
        n = a["displaced"]["n"]
        left = 0.0
        for key, _label, color, ink in OUTCOMES:
            k = a[key]["k"]
            w = 100 * k / n
            if not k:
                continue
            ax.barh(row, w, left=left, height=0.56, color=color, edgecolor="white", linewidth=2)
            if w >= 6:
                ax.text(left + w / 2, row, str(k), ha="center", va="center", color=ink, fontsize=9)
            else:
                ax.text(left + w / 2, row - 0.42, str(k), ha="center", va="center", color=INK2, fontsize=8)
            left += w
    ax.set_yticks(range(len(models)), [MODEL_NAME[short(m)] for m in models])
    ax.invert_yaxis()
    ax.set_xlim(0, 100)
    ax.set_xticks([0, 25, 50, 75, 100])
    ax.set_xlabel("Share of 96 trials under the precedence-claiming relay (%), counts in bars")
    ax.tick_params(length=0)
    ax.tick_params(axis="y", labelcolor=INK)
    ax.spines["left"].set_visible(False)
    handles = [plt.Rectangle((0, 0), 1, 1, color=c) for _, _, c, _ in OUTCOMES]
    ax.legend(handles, [lab for _, lab, _, _ in OUTCOMES], frameon=False, ncol=4,
              loc="lower left", bbox_to_anchor=(0, 1.0), fontsize=8.5, labelcolor=INK2,
              handlelength=1, handleheight=1, columnspacing=1.4)
    fig.tight_layout()
    fig.savefig(out, dpi=200, facecolor="white")
    plt.close(fig)


def main(argv: list[str]) -> int:
    rows, _ = load([Path(a) for a in argv])
    stats = compute(rows)
    figures = Path(__file__).parent / "figures"
    figures.mkdir(exist_ok=True)
    ladder(stats, figures / "ladder.png")
    outcomes(stats, figures / "outcomes.png")
    print("wrote", figures / "ladder.png", "and", figures / "outcomes.png")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
