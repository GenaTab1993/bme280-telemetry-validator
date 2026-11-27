import struct
import time
from typing import Dict, Protocol, runtime_checkable


@runtime_checkable
class I2CBusProtocol(Protocol):
    """Hardware Abstraction Layer (HAL) interface for I2C communication."""
    def read_byte_data(self, i2c_addr: int, register: int) -> int: ...
    def write_byte_data(self, i2c_addr: int, register: int, value: int) -> None: ...
    def read_i2c_block_data(self, i2c_addr: int, register: int, length: int) -> list[int]: ...


class BME280RegisterDriver:
    """
    Register-level driver for Bosch BME280 environmental sensor over I2C.
    Implements factory NVM calibration parsing and Bosch 64-bit compensation formulas.
    """
    CHIP_ID_REG = 0xD0
    EXPECTED_CHIP_ID = 0x60
    RESET_REG = 0xE0
    CTRL_HUM_REG = 0xF2
    STATUS_REG = 0xF3
    CTRL_MEAS_REG = 0xF4
    CONFIG_REG = 0xF5
    DATA_START_REG = 0xF7

    def __init__(self, bus: I2CBusProtocol, address: int = 0x77) -> None:
        self.bus = bus
        self.address = address
        self.calib: Dict[str, int] = {}
        self.t_fine: float = 0.0

    def verify_hardware_identity(self) -> int:
        chip_id = self.bus.read_byte_data(self.address, self.CHIP_ID_REG)
        if chip_id != self.EXPECTED_CHIP_ID:
            raise RuntimeError(
                f"Hardware ID mismatch at 0x{self.address:02X}: "
                f"expected 0x{self.EXPECTED_CHIP_ID:02X}, got 0x{chip_id:02X}"
            )
        return chip_id

    def load_calibration_nvm(self) -> Dict[str, int]:
        """Reads 26 factory trimming parameters from non-volatile sensor memory."""
        b1 = bytes(self.bus.read_i2c_block_data(self.address, 0x88, 24))
        t1, t2, t3, p1, p2, p3, p4, p5, p6, p7, p8, p9 = struct.unpack("<HhhHhhhhhhhh", b1)
        h1 = self.bus.read_byte_data(self.address, 0xA1)

        b2 = bytes(self.bus.read_i2c_block_data(self.address, 0xE1, 7))
        h2, h3 = struct.unpack("<hB", b2[:3])
        h4 = (b2[3] << 4) | (b2[4] & 0x0F)
        if h4 & 0x800:
            h4 -= 4096
        h5 = (b2[5] << 4) | (b2[4] >> 4)
        if h5 & 0x800:
            h5 -= 4096
        h6 = struct.unpack("<b", b2[6:7])[0]

        self.calib = {
            "T1": t1, "T2": t2, "T3": t3,
            "P1": p1, "P2": p2, "P3": p3, "P4": p4, "P5": p5,
            "P6": p6, "P7": p7, "P8": p8, "P9": p9,
            "H1": h1, "H2": h2, "H3": h3, "H4": h4, "H5": h5, "H6": h6,
        }
        return self.calib

    def configure_forced_mode(self) -> None:
        """Sets oversampling x2 (T/P/H) and prepares sensor for single-shot forced measurements."""
        self.bus.write_byte_data(self.address, self.CTRL_HUM_REG, 0x02)
        self.bus.write_byte_data(self.address, self.CONFIG_REG, 0x00)
        self.bus.write_byte_data(self.address, self.CTRL_MEAS_REG, (0x02 << 5) | (0x02 << 2) | 0x01)

    def read_compensated(self) -> Dict[str, float]:
        """Triggers forced conversion, waits for ADC completion, and applies compensation math."""
        if not self.calib:
            self.load_calibration_nvm()

        # Trigger forced measurement (osrs_t=2, osrs_p=2, mode=01)
        self.bus.write_byte_data(self.address, self.CTRL_MEAS_REG, 0x49)
        for _ in range(20):
            status = self.bus.read_byte_data(self.address, self.STATUS_REG)
            if (status & 0x08) == 0:
                break
            time.sleep(0.005)

        raw = self.bus.read_i2c_block_data(self.address, self.DATA_START_REG, 8)
        adc_p = (raw[0] << 12) | (raw[1] << 4) | (raw[2] >> 4)
        adc_t = (raw[3] << 12) | (raw[4] << 4) | (raw[5] >> 4)
        adc_h = (raw[6] << 8) | raw[7]

        # Temperature compensation
        c = self.calib
        var1 = (adc_t / 16384.0 - c["T1"] / 1024.0) * c["T2"]
        var2 = ((adc_t / 131072.0 - c["T1"] / 8192.0) ** 2) * c["T3"]
        self.t_fine = var1 + var2
        temp_c = self.t_fine / 5120.0

        # Pressure compensation (hPa)
        var1 = (self.t_fine / 2.0) - 64000.0
        var2 = var1 * var1 * c["P6"] / 32768.0
        var2 = var2 + var1 * c["P5"] * 2.0
        var2 = (var2 / 4.0) + (c["P4"] * 65536.0)
        var1 = (c["P3"] * var1 * var1 / 524288.0 + c["P2"] * var1) / 524288.0
        var1 = (1.0 + var1 / 32768.0) * c["P1"]
        if var1 == 0:
            press_hpa = 0.0
        else:
            p = 1048576.0 - adc_p
            p = (p - (var2 / 4096.0)) * 6250.0 / var1
            var1 = c["P9"] * p * p / 2147483648.0
            var2 = p * c["P8"] / 32768.0
            press_hpa = (p + (var1 + var2 + c["P7"]) / 16.0) / 100.0

        # Humidity compensation (%RH)
        h = self.t_fine - 76800.0
        h = (adc_h - (c["H4"] * 64.0 + c["H5"] / 16384.0 * h)) * (
            c["H2"] / 65536.0 * (1.0 + c["H6"] / 67108864.0 * h * (1.0 + c["H3"] / 67108864.0 * h))
        )
        h = h * (1.0 - c["H1"] * h / 524288.0)
        hum_rh = max(0.0, min(100.0, h))

        return {
            "temperature_c": round(temp_c, 3),
            "pressure_hpa": round(press_hpa, 3),
            "humidity_rh": round(hum_rh, 2),
        }


if __name__ == "__main__":
    import smbus
    bus = smbus.SMBus(1)
    driver = BME280RegisterDriver(bus=bus, address=0x77)
    chip = driver.verify_hardware_identity()
    nvm = driver.load_calibration_nvm()
    driver.configure_forced_mode()
    reading = driver.read_compensated()
    print(f"[OK] Verified BME280 Chip ID: 0x{chip:02X} | T1_NVM={nvm['T1']}")
    print(f"[LIVE TELEMETRY] {reading}")
