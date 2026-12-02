from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch

fig, ax = plt.subplots(figsize=(8, 8))
ax.set_xlim(0, 8); ax.set_ylim(0, 8); ax.axis("off")
labels = ["Клієнт і REST API", "Гаманець Ed25519", "Мемпул транзакцій", "Майнер і Proof of Work",
          "Блоки та дерево Меркла", "Перевірка ланцюга і баланс", "HTTP-вузли 8101–8103"]
ys = [7.0, 5.9, 4.8, 3.7, 2.6, 1.5, .4]
for label, y in zip(labels, ys):
    box = FancyBboxPatch((1.5, y), 5, .62, boxstyle="round,pad=0.1", facecolor="#e8f4f8", edgecolor="#176b87", linewidth=1.5)
    ax.add_patch(box)
    ax.text(4, y+.31, label, ha="center", va="center", fontsize=11)
for top, bottom in zip(ys, ys[1:]):
    ax.annotate("", xy=(4, bottom+.68), xytext=(4, top-.04), arrowprops={"arrowstyle":"->", "color":"#555", "lw":1.5})
ax.set_title("Модулі навчального блокчейну та послідовність обробки", fontsize=14, pad=14)
fig.tight_layout()
fig.savefig(Path("../images/architecture.png"), dpi=180, bbox_inches="tight")
fig.savefig(Path("../artifacts/architecture.png"), dpi=180, bbox_inches="tight")
