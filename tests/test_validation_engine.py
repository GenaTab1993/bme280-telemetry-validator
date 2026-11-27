from pathlib import Path
import numpy as np
import pytest

from bme280_driver import BME280RegisterDriver
from telemetry_validator import EnvironmentalValidationEngine, compute_allan_deviation


class MockBME280I2CBus:
    """Deterministic register-level emulator of a Bosch BME280 sensor over I2C."""

    def __init__(self, chip_id: int = 0x60, inject_spike_on_call: int = -1) -> None:
        self.chip_id = chip_id
        self.inject_spike_on_call = inject_spike_on_call
        self.read_count = 0
        self.registers: dict[int, int] = {
            0xD0: chip_id,
            0xF3: 0x00,  # Status ready
        }
        # Realistic Bosch NVM calibration parameters (T1=28245, T2=26400, T3=50)
        self.nvm_88_9f = [
            0x55, 0x6E,  # T1 = 28245
            0x20, 0x67,  # T2 = 26400
            0x32, 0x00,  # T3 = 50
            0x70, 0x8E,  # P1 = 36464
            0xD6, 0xD5,  # P2 = -10794
            0xD0, 0x0B,  # P3 = 3024
            0x27, 0x0B,  # P4 = 2855
            0x8C, 0x00,  # P5 = 140
            0xF9, 0xFF,  # P6 = -7
            0x8C, 0x3C,  # P7 = 15500
            0xF8, 0xC6,  # P8 = -14600
            0x70, 0x17,  # P9 = 6000
        ]
        self.registers[0xA1] = 75  # H1
        self.nvm_e1_e7 = [0x6A, 0x01, 0x00, 0x14, 0x25, 0x03, 0x1E]

    def read_byte_data(self, i2c_addr: int, register: int) -> int:
        return self.registers.get(register, 0x00)

    def write_byte_data(self, i2c_addr: int, register: int, value: int) -> None:
        self.registers[register] = value

    def read_i2c_block_data(self, i2c_addr: int, register: int, length: int) -> list[int]:
        if register == 0x88:
            return self.nvm_88_9f[:length]
        if register == 0xE1:
            return self.nvm_e1_e7[:length]
        if register == 0xF7:
            self.read_count += 1
            # Raw ADC ~24.2C vs spike ~45.0C
            if self.read_count == self.inject_spike_on_call:
                return [0x50, 0x00, 0x00, 0x95, 0x00, 0x00, 0x60, 0x00]
            return [0x55, 0x40, 0x00, 0x82, 0x60, 0x00, 0x68, 0x00]
        return [0x00] * length


def test_hardware_identity_verification_passes() -> None:
    bus = MockBME280I2CBus(chip_id=0x60)
    driver = BME280RegisterDriver(bus=bus, address=0x77)
    assert driver.verify_hardware_identity() == 0x60


def test_hardware_identity_mismatch_raises() -> None:
    bus = MockBME280I2CBus(chip_id=0x58)  # Wrong chip ID (e.g., BMP280)
    driver = BME280RegisterDriver(bus=bus, address=0x77)
    with pytest.raises(RuntimeError, match="Hardware ID mismatch"):
        driver.verify_hardware_identity()


def test_nominal_validation_campaign_exports_artifacts(tmp_path: Path) -> None:
    bus = MockBME280I2CBus(chip_id=0x60)
    driver = BME280RegisterDriver(bus=bus, address=0x77)
    engine = EnvironmentalValidationEngine(driver=driver, temp_bounds_c=(18.0, 30.0))

    summary = engine.run_validation_campaign(num_samples=6, interval_s=0.0, output_dir=tmp_path)

    assert summary["validation_passed"] is True
    assert summary["anomaly_count"] == 0
    assert (tmp_path / "telemetry_campaign.csv").exists()
    assert (tmp_path / "validation_summary.json").exists()


def test_thermal_anomaly_spike_is_flagged() -> None:
    bus = MockBME280I2CBus(chip_id=0x60, inject_spike_on_call=5)
    driver = BME280RegisterDriver(bus=bus, address=0x77)
    engine = EnvironmentalValidationEngine(driver=driver, temp_bounds_c=(18.0, 30.0))

    summary = engine.run_validation_campaign(num_samples=5, interval_s=0.0)

    assert summary["validation_passed"] is False
    assert summary["anomaly_count"] == 1


def test_allan_deviation_quantifies_noise_floor() -> None:
    rng = np.random.default_rng(42)
    white_noise = 24.0 + rng.normal(0.0, 0.01, size=100)
    stats = compute_allan_deviation(white_noise, sample_interval_s=1.0)
    assert 0.007 < stats["adev_tau1_c"] < 0.013
    assert stats["adev_tau2_c"] < stats["adev_tau1_c"]


def test_stability_plot_generation(tmp_path: Path) -> None:
    from plot_stability import generate_stability_report
    out_png = generate_stability_report(Path("logs/telemetry_campaign.csv"), tmp_path / "plot.png")
    assert out_png.exists()
    assert out_png.stat().st_size > 5000
