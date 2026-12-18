"""Optional chart regeneration from the JSONL capture. Requires Matplotlib."""
import json
from pathlib import Path
from matplotlib import pyplot as plt
from matplotlib.ticker import FixedLocator, FixedFormatter

path = Path(__file__).with_name("scaling.jsonl")
rows = [json.loads(line) for line in path.read_text().splitlines()]
fig, axes = plt.subplots(1, 2, figsize=(11, 5.3), sharey=True)
fig.subplots_adjust(left=.11, top=.76, bottom=.20, right=.97, wspace=.13)
for ax, sharing in zip(axes, ("high", "low")):
    for kind, field, label, color, marker in [
        ("sparse", "update_ms", "Local update", "#017968", "o"),
        ("broad", "update_ms", "Global update", "#b84621", "s"),
        ("broad", "scan_ms", "Compiled scan", "#344981", "^"),
    ]:
        subset = [r for r in rows if r.get("kind") == kind and r["sharing"] == sharing]
        ax.loglog([r["n"] for r in subset],
                  [r[field][0] if field == "update_ms" else r[field] for r in subset],
                  color=color, label=label, marker=marker, lw=2, ms=6)
    ax.set_title(f"{sharing.capitalize()} sharing", loc="left", fontsize=12, fontweight="bold")
    ax.grid(axis="y", color="#dee3e6", lw=.8)
    ax.spines[:].set_visible(False)
    ax.xaxis.set_major_locator(FixedLocator([1000, 10000, 100000, 1000000]))
    ax.xaxis.set_major_formatter(FixedFormatter(["1k", "10k", "100k", "1M"]))
    ax.set_yticks([.001, .01, .1, 1, 10, 100, 1000], ["0.001", "0.01", "0.1", "1", "10", "100", "1,000"])
    ax.minorticks_off()
    ax.tick_params(length=0, pad=5)
    ax.set_xlabel("Decisions", labelpad=8)
axes[0].set_ylabel("Median time (ms, log scale)", labelpad=8)
fig.text(.11, .92, "Local edits stay cheap as the portfolio grows", fontsize=17, fontweight="bold")
fig.legend(*axes[0].get_legend_handles_labels(), ncol=3, frameon=False, loc="upper right",
           bbox_to_anchor=(.98, .90))
fig.text(.11, .033, "Synthetic portfolios, seeds 7 and 31. Global updates include reporting changed IDs. Scans rebuild actions only.", fontsize=10)
fig.savefig(path.with_suffix(".png"), dpi=150)
