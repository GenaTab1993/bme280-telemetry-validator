import csv
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


def compute_allan_curve(series: np.ndarray, dt: float = 1.0) -> tuple[np.ndarray, np.ndarray]:
    """Computes overlapping Allan Deviation across multiple averaging times (tau)."""
    n = len(series)
    max_m = max(1, n // 3)
    taus = []
    adevs = []
    for m in range(1, max_m + 1):
        stride = n - 2 * m + 1
        if stride < 2:
            break
        csum = np.concatenate(([0.0], np.cumsum(series)))
        avgs = (csum[m:] - csum[:-m]) / m
        diffs = avgs[m:] - avgs[:-m]
        adev = float(np.sqrt(0.5 * np.mean(diffs ** 2)))
        taus.append(m * dt)
        adevs.append(adev)
    return np.array(taus), np.array(adevs)


def generate_stability_report(csv_path: Path, output_png: Path) -> Path:
    """Generates a two-panel telemetry & Allan Deviation engineering plot."""
    rows = list(csv.DictReader(csv_path.open("r", encoding="utf-8")))
    idx = np.array([int(r["sample_index"]) for r in rows])
    amb_temp = np.array([float(r["ambient_temp_c"]) for r in rows])
    soc_temp = np.array([float(r["soc_temp_c"]) for r in rows])

    mean_t = float(np.mean(amb_temp))
    std_t = float(np.std(amb_temp, ddof=1)) if len(amb_temp) > 1 else 0.0
    taus, adevs = compute_allan_curve(amb_temp, dt=1.0)

    output_png.parent.mkdir(parents=True, exist_ok=True)
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(9, 6.5), dpi=150)
    fig.patch.set_facecolor("#0d1117")

    for ax in (ax1, ax2):
        ax.set_facecolor("#161b22")
        ax.tick_params(colors="#c9d1d9")
        for spine in ax.spines.values():
            spine.set_color("#30363d")
        ax.grid(True, which="both", linestyle="--", linewidth=0.5, color="#30363d", alpha=0.7)

    ax1.plot(idx, amb_temp, marker="o", color="#58a6ff", linewidth=1.8, label="BME280 Ambient Temp (°C)")
    ax1.axhline(mean_t, color="#3fb950", linestyle="-", linewidth=1.2, label=f"Mean: {mean_t:.3f} °C")
    ax1.fill_between(
        idx, mean_t - 3 * std_t, mean_t + 3 * std_t,
        color="#3fb950", alpha=0.15, label=f"±3σ Envelope (±{3*std_t:.4f} °C)"
    )
    ax1.set_title(
        f"Live Hardware Thermal Stability & Allan Deviation (SoC Mean: {np.mean(soc_temp):.2f} °C)",
        color="#f0f6fc", fontsize=11, fontweight="bold", pad=10
    )
    ax1.set_ylabel("Ambient Temp (°C)", color="#c9d1d9")
    ax1.set_xlabel("Sample Index (1 Hz Acquisition)", color="#c9d1d9")
    ax1.legend(loc="upper right", facecolor="#0d1117", edgecolor="#30363d", labelcolor="#c9d1d9", fontsize=8.5)

    ax2.loglog(taus, adevs, marker="s", color="#f78166", linewidth=1.8, label="Overlapping ADEV σ_y(τ)")
    ax2.set_ylabel("Allan Deviation σ (°C)", color="#c9d1d9")
    ax2.set_xlabel("Averaging Time τ (seconds)", color="#c9d1d9")
    ax2.legend(loc="upper right", facecolor="#0d1117", edgecolor="#30363d", labelcolor="#c9d1d9", fontsize=8.5)

    plt.tight_layout()
    fig.savefig(output_png, facecolor=fig.get_facecolor())
    plt.close(fig)
    return output_png


if __name__ == "__main__":
    out = generate_stability_report(Path("logs/telemetry_campaign.csv"), Path("docs/stability_report.png"))
    print(f"[OK] Generated stability plot: {out}")
