"""Построение графиков результатов (matplotlib). Кириллица — шрифт DejaVu Sans."""
import io
import textwrap


def poll_bar_chart(title: str, labels, values) -> bytes:
    """Столбчатая диаграмма: сверху название, снизу варианты, столбцы — голоса."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    n = len(labels)
    fig, ax = plt.subplots(figsize=(max(6.0, n * 1.7), 5.2), dpi=130)

    wrapped = ["\n".join(textwrap.wrap(str(l), 16)) or str(l) for l in labels]
    ax.bar(range(n), values, color="#4a76a8", width=0.62, zorder=3)

    ax.set_xticks(range(n))
    ax.set_xticklabels(wrapped, fontsize=10)
    ax.set_ylabel("Голосов", fontsize=11)
    ax.set_title("\n".join(textwrap.wrap(title, 44)), fontsize=14, fontweight="bold", pad=14)

    top = max(list(values) + [1])
    ax.set_ylim(0, top * 1.18)
    for i, v in enumerate(values):
        ax.text(i, v + top * 0.02, str(v), ha="center", va="bottom",
                fontsize=12, fontweight="bold", color="#2a2a2a")

    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="y", linestyle="--", alpha=0.4, zorder=0)
    ax.margins(x=0.04)
    fig.tight_layout()

    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()
