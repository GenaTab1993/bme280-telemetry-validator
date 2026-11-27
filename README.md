# Embedded Hardware & Environmental Telemetry Validator (`BME280` + `Raspberry Pi 3B+`)

![CI Status](https://github.com/GenaTab1993/bme280-telemetry-validator/actions/workflows/ci.yml/badge.svg)

A register-level I2C hardware driver, Linux system telemetry collector, and physical stability validation engine built for optical bench and laboratory environment qualification.

## Architecture & Engineering Highlights

1. **Bare-Metal I2C Register Driver (`src/bme280_driver.py`):**
   - Verifies physical silicon identity via register `0xD0` (`Chip ID = 0x60`).
   - Parses 26 factory-trimmed calibration constants directly from sensor NVM (`0x88–0xA1`, `0xE1–0xE7`).
   - Executes single-shot `Forced Mode` ADC conversions and applies Bosch 64-bit temperature, barometric pressure, and relative humidity compensation math without third-party sensor wrappers.
2. **Linux Kernel Health & Physical Stability Engine (`src/telemetry_validator.py`):**
   - Correlates external ambient telemetry with Raspberry Pi SoC thermal sensors (`/sys/class/thermal/thermal_zone0/temp`) and power throttling flags (`vcgencmd get_throttled`).
   - Computes two-sample **Allan Deviation (`ADEV`)**, thermal drift rate (`°C/min`), and dynamic `Z-score` anomaly flags to validate environmental stability for sensitive optical/photonic setups.
3. **Hardware Abstraction Layer (`I2CBusProtocol`) & CI/CD (`tests/test_validation_engine.py`):**
   - Decouples physical `smbus` calls from core validation logic via a deterministic register-level `MockBME280I2CBus`, enabling automated regression testing in GitHub Actions.

## Live Hardware Benchmark (`Raspberry Pi 3B+` + `SparkFun BME280 Qwiic`)

Measured directly on physical hardware (`I2C Bus 1`, Address `0x77`, Factory `T1_NVM = 28245`):

| Metric | Live Hardware Result |
| :--- | :--- |
| **Ambient Temperature Mean** | `24.429 °C (120s Campaign)` |
| **Short-Term Stability (`σ`)** | `0.0448 °C` |
| **Allan Deviation (`τ = 1.0 s`)** | `0.00411 °C (τ=1s) -> 0.00402 °C (τ=2s)` |
| **Thermal Drift Rate** | `-0.0605 °C/min (8 drift flags caught)` |
| **Barometric Pressure Mean** | `1009.916 hPa` |
| **SoC Temperature / Undervoltage** | `42.99 °C` / `False (0x0)` |

## Quickstart

```bash
# Run hardware-in-the-loop validation campaign on Raspberry Pi
python3 src/telemetry_validator.py

# Run register-level HAL regression tests
pytest -v
```

## Automated Stability & Allan Deviation Visualization

Generated directly from live Raspberry Pi 3B+ hardware telemetry (`src/plot_stability.py`):

![Thermal Stability and Allan Deviation](docs/stability_report.png)

## Real-Time Web Telemetry Dashboard

Includes a lightweight zero-dependency HTTP dashboard (`src/live_dashboard.py`) streaming live 1 Hz register readings, SoC health, and real-time Allan Deviation over the local network (`http://<pi-ip>:8080`).

![Live Web Telemetry Dashboard](https://github.com/GenaTab1993/bme280-telemetry-validator/raw/main/docs/live_dashboard.png)

## License
This project is licensed under the MIT License. See the [LICENSE](LICENSE) file for details.
