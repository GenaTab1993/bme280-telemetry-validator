import csv
import json
import subprocess
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np

from bme280_driver import BME280RegisterDriver


@dataclass
class TelemetrySample:
    timestamp_utc: str
    sample_index: int
    ambient_temp_c: float
    pressure_hpa: float
    humidity_rh: float
    soc_temp_c: float
    throttled_flags: str
    undervoltage_detected: bool
    anomaly_flag: bool


def read_linux_system_health() -> tuple[float, str, bool]:
    """Reads SoC thermal sensor from sysfs and hardware power/throttling flags."""
    thermal_path = Path("/sys/class/thermal/thermal_zone0/temp")
    if thermal_path.exists():
        soc_temp_c = round(int(thermal_path.read_text().strip()) / 1000.0, 2)
    else:
        soc_temp_c = 42.0  # Fallback for CI/Mock environments

    try:
        out = subprocess.check_output(["vcgencmd", "get_throttled"], text=True).strip()
        flags_hex = out.split("=")[-1]
        undervoltage = (int(flags_hex, 16) & 0x1) != 0
    except Exception:
        flags_hex = "0x0"
        undervoltage = False

    return soc_temp_c, flags_hex, undervoltage


def compute_allan_deviation(series: np.ndarray, sample_interval_s: float = 1.0) -> Dict[str, float]:
    """
    Computes two-sample Allan Deviation (ADEV) at tau = 1*dt and tau = 2*dt
    to quantify short-term thermal stability of an optical/lab bench.
    """
    n = len(series)
    if n < 4:
        return {"adev_tau1_c": 0.0, "adev_tau2_c": 0.0}

    diffs_1 = np.diff(series)
    adev_1 = float(np.sqrt(0.5 * np.mean(diffs_1 ** 2)))

    # Non-overlapping 2-sample averages for tau = 2 * dt
    even_n = n - (n % 2)
    means_2 = 0.5 * (series[:even_n:2] + series[1:even_n:2])
    diffs_2 = np.diff(means_2)
    adev_2 = float(np.sqrt(0.5 * np.mean(diffs_2 ** 2))) if len(diffs_2) > 0 else adev_1

    return {
        "tau1_s": round(sample_interval_s, 2),
        "adev_tau1_c": round(adev_1, 5),
        "tau2_s": round(2.0 * sample_interval_s, 2),
        "adev_tau2_c": round(adev_2, 5),
    }


class EnvironmentalValidationEngine:
    """Orchestrates hardware acquisition, anomaly detection, and stability validation."""

    def __init__(
        self,
        driver: BME280RegisterDriver,
        temp_bounds_c: tuple[float, float] = (18.0, 28.0),
        z_threshold: float = 3.0,
    ) -> None:
        self.driver = driver
        self.temp_bounds_c = temp_bounds_c
        self.z_threshold = z_threshold
        self.samples: List[TelemetrySample] = []

    def run_validation_campaign(
        self,
        num_samples: int = 10,
        interval_s: float = 1.0,
        output_dir: Optional[Path] = None,
    ) -> Dict[str, object]:
        self.driver.verify_hardware_identity()
        self.driver.load_calibration_nvm()
        self.driver.configure_forced_mode()
        self.samples.clear()

        temp_history: List[float] = []

        for idx in range(num_samples):
            env = self.driver.read_compensated()
            soc_temp, flags_hex, undervoltage = read_linux_system_health()
            temp_c = env["temperature_c"]

            out_of_bounds = not (self.temp_bounds_c[0] <= temp_c <= self.temp_bounds_c[1])
            z_anomaly = False
            if len(temp_history) >= 3:
                mean_t = float(np.mean(temp_history))
                std_t = float(np.std(temp_history, ddof=1))
                if std_t > 1e-6 and abs(temp_c - mean_t) / std_t > self.z_threshold:
                    z_anomaly = True

            anomaly = out_of_bounds or z_anomaly or undervoltage
            temp_history.append(temp_c)

            sample = TelemetrySample(
                timestamp_utc=datetime.now(timezone.utc).isoformat(),
                sample_index=idx,
                ambient_temp_c=temp_c,
                pressure_hpa=env["pressure_hpa"],
                humidity_rh=env["humidity_rh"],
                soc_temp_c=soc_temp,
                throttled_flags=flags_hex,
                undervoltage_detected=undervoltage,
                anomaly_flag=anomaly,
            )
            self.samples.append(sample)

            if idx < num_samples - 1 and interval_s > 0:
                time.sleep(interval_s)

        temps = np.array([s.ambient_temp_c for s in self.samples])
        pressures = np.array([s.pressure_hpa for s in self.samples])
        soc_temps = np.array([s.soc_temp_c for s in self.samples])

        allan_stats = compute_allan_deviation(temps, sample_interval_s=interval_s)
        drift_c_per_min = float((temps[-1] - temps[0]) / max(1e-6, (num_samples - 1) * interval_s / 60.0))
        anomaly_count = sum(1 for s in self.samples if s.anomaly_flag)

        report = {
            "validation_passed": anomaly_count == 0,
            "sample_count": num_samples,
            "anomaly_count": anomaly_count,
            "ambient_temp_mean_c": round(float(np.mean(temps)), 3),
            "ambient_temp_std_c": round(float(np.std(temps, ddof=1)) if num_samples > 1 else 0.0, 4),
            "thermal_drift_c_per_min": round(drift_c_per_min, 4),
            "pressure_mean_hpa": round(float(np.mean(pressures)), 3),
            "soc_temp_mean_c": round(float(np.mean(soc_temps)), 2),
            "stability_metrics": allan_stats,
        }

        if output_dir is not None:
            output_dir.mkdir(parents=True, exist_ok=True)
            csv_path = output_dir / "telemetry_campaign.csv"
            with csv_path.open("w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=list(asdict(self.samples[0]).keys()))
                writer.writeheader()
                for s in self.samples:
                    writer.writerow(asdict(s))

            json_path = output_dir / "validation_summary.json"
            json_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

        return report


if __name__ == "__main__":
    import smbus
    bus = smbus.SMBus(1)
    driver = BME280RegisterDriver(bus=bus, address=0x77)
    engine = EnvironmentalValidationEngine(driver=driver)
    print("Running 10-second live hardware & environmental validation campaign...")
    summary = engine.run_validation_campaign(num_samples=10, interval_s=1.0, output_dir=Path("logs"))
    print(json.dumps(summary, indent=2))
