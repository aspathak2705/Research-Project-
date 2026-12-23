"""Deterministic hardware simulators for Stage A sandbox testing only.

Safety invariants:
- Never auto-imported or silently activated by real hardware code paths.
- Explicit ``is_simulated = True`` marker on every simulator instance.
- ``require_simulation_mode()`` checks ``HEMOPI_SIMULATION_MODE=1`` when
  enforcing environment-gated activation.
- Never performs Linux I2C, SMBus, GPIO, or Blinka hardware access.
"""

from __future__ import annotations

import math
import os
import time
from dataclasses import dataclass
from typing import Sequence

from hardware.as7341 import AS7341Reading, AS7341Sensor
from hardware.max30102 import Max30102Reading
from utils.exceptions import HardwareError

SIMULATION_ENV_VAR = "HEMOPI_SIMULATION_MODE"


def is_simulation_env_enabled() -> bool:
    return os.getenv(SIMULATION_ENV_VAR, "0").strip().lower() in {"1", "true", "yes"}


def require_simulation_mode() -> None:
    if not is_simulation_env_enabled():
        raise RuntimeError(
            f"Simulation blocked: set {SIMULATION_ENV_VAR}=1 explicitly for sandbox testing."
        )


@dataclass
class Max30102FaultConfig:
    init_error: bool = False
    bad_part_id: bool = False
    no_finger: bool = False
    zero_signal: bool = False
    adc_out_of_range: bool = False
    stale_after_sample: int | None = None
    overflow_on_samples: tuple[int, ...] = ()
    overflow_count: int = 1
    read_error_on_sample: int | None = None


@dataclass
class AS7341FaultConfig:
    init_error: bool = False
    bad_chip_id: bool = False
    all_zero: bool = False
    near_zero: bool = False
    constant_spectrum: bool = False
    saturated_channel: str | None = None
    saturation_value: int = 65_525
    measurement_incomplete_on_sample: int | None = None
    smux_incomplete_on_sample: int | None = None
    read_error_on_sample: int | None = None


class SimulatedMAX30102Sensor:
    """Deterministic MAX30102 simulator matching MAX30102Sensor interface."""

    ADDRESS = 0x57
    EXPECTED_PART_ID = 0x15
    DEFAULT_FINGER_THRESHOLD = 15_000
    is_simulated: bool = True

    def __init__(
        self,
        finger_threshold: int = DEFAULT_FINGER_THRESHOLD,
        faults: Max30102FaultConfig | None = None,
        base_red: int = 52_000,
        base_ir: int = 65_000,
        ac_amplitude: int = 600,
    ) -> None:
        self.finger_threshold = finger_threshold
        self.faults = faults or Max30102FaultConfig()
        self.base_red = base_red
        self.base_ir = base_ir
        self.ac_amplitude = ac_amplitude
        self.initialized = False
        self.closed = False
        self._sample_idx = 0
        self._last_sample = Max30102Reading(
            red=0,
            ir=0,
            finger_detected=False,
            overflow_count=0,
            fresh=False,
            timestamp=0.0,
        )

    def initialize(self) -> None:
        if self.faults.init_error:
            raise HardwareError("Simulated MAX30102 initialization failure.")
        if self.faults.bad_part_id:
            raise HardwareError("Simulated MAX30102 Part ID mismatch (got 0x00, expected 0x15).")
        self.initialized = True
        self.closed = False
        self._sample_idx = 0

    def read_sample_reading(self, timeout_sec: float = 0.5) -> Max30102Reading:
        if not self.initialized:
            raise HardwareError("Simulated MAX30102 not initialized.")

        idx = self._sample_idx
        self._sample_idx += 1

        if self.faults.read_error_on_sample is not None and idx == self.faults.read_error_on_sample:
            raise HardwareError(f"Simulated MAX30102 I2C read failure on sample {idx}.")

        if self.faults.stale_after_sample is not None and idx >= self.faults.stale_after_sample:
            self._last_sample = Max30102Reading(
                red=self._last_sample.red,
                ir=self._last_sample.ir,
                finger_detected=self._last_sample.finger_detected,
                overflow_count=0,
                fresh=False,
                timestamp=self._last_sample.timestamp,
            )
            return self._last_sample

        wave = math.sin((idx * 2.0 * math.pi) / 8.0)
        if self.faults.zero_signal:
            red, ir = 0, 0
        elif self.faults.adc_out_of_range:
            red, ir = 300_000, 300_000
        elif self.faults.no_finger:
            red = 2_000 + int(wave * 20)
            ir = 3_000 + int(wave * 20)
        else:
            red = int(self.base_red + wave * (self.ac_amplitude * 0.7))
            ir = int(self.base_ir + wave * self.ac_amplitude)

        ovf = self.faults.overflow_count if idx in self.faults.overflow_on_samples else 0
        reading = Max30102Reading(
            red=red,
            ir=ir,
            finger_detected=ir >= self.finger_threshold,
            overflow_count=ovf,
            fresh=True,
            timestamp=1_700_000_000.0 + idx * 0.1,
        )
        self._last_sample = reading
        return reading

    def read_sample(self) -> dict[str, int]:
        reading = self.read_sample_reading()
        return {
            "red": reading.red,
            "ir": reading.ir,
            "overflow_counter": reading.overflow_count,
            "fresh": 1 if reading.fresh else 0,
        }

    def read_batch_samples(self, max_samples: int = 32) -> list[Max30102Reading]:
        count = max(1, min(max_samples, 4))
        return [self.read_sample_reading() for _ in range(count)]

    def finger_detected(self) -> bool:
        if self._last_sample.timestamp == 0.0:
            self.read_sample_reading()
        return self._last_sample.ir >= self.finger_threshold

    def close(self) -> None:
        self.closed = True


class SimulatedAS7341Sensor:
    """Deterministic AS7341 simulator matching AS7341Sensor interface."""

    ADDRESS = 0x39
    CHANNEL_KEYS: Sequence[str] = AS7341Sensor.CHANNEL_KEYS
    is_simulated: bool = True

    _BASE_SPECTRUM = {
        "415": 420,
        "445": 890,
        "480": 1_340,
        "515": 1_920,
        "555": 2_450,
        "590": 3_110,
        "630": 3_880,
        "680": 4_250,
    }

    def __init__(
        self,
        integration_time_ms: float = 200.0,
        gain: int = 128,
        faults: AS7341FaultConfig | None = None,
    ) -> None:
        self.integration_time_ms = integration_time_ms
        self.gain = gain
        self.faults = faults or AS7341FaultConfig()
        self.initialized = False
        self.closed = False
        self._sample_idx = 0

    def initialize(self) -> None:
        if self.faults.init_error:
            raise HardwareError("Simulated AS7341 initialization failure.")
        if self.faults.bad_chip_id:
            raise HardwareError("Simulated AS7341 chip ID mismatch.")
        self.initialized = True
        self.closed = False
        self._sample_idx = 0

    def read_channels(self) -> dict[str, int]:
        if not self.initialized:
            raise HardwareError("Simulated AS7341 not initialized.")

        idx = self._sample_idx
        self._sample_idx += 1

        if self.faults.read_error_on_sample is not None and idx == self.faults.read_error_on_sample:
            raise HardwareError(f"Simulated AS7341 I2C read failure on sample {idx}.")

        if self.faults.all_zero:
            return {ch: 0 for ch in self.CHANNEL_KEYS}
        if self.faults.near_zero:
            return {ch: (i % 4) + 1 for i, ch in enumerate(self.CHANNEL_KEYS)}
        if self.faults.constant_spectrum:
            return {ch: 1_234 for ch in self.CHANNEL_KEYS}

        # Deterministic slight ripple per sample to mimic physical noise without RNG
        ripple = (idx % 5) * 3
        channels = {ch: base + ripple + i for i, (ch, base) in enumerate(self._BASE_SPECTRUM.items())}
        if self.faults.saturated_channel and self.faults.saturated_channel in channels:
            channels[self.faults.saturated_channel] = self.faults.saturation_value
        return channels

    def read_sample(self) -> AS7341Reading:
        idx = self._sample_idx
        channels = self.read_channels()
        saturated = any(val >= 60_000 for val in channels.values())
        meas_ok = self.faults.measurement_incomplete_on_sample != idx
        smux_ok = self.faults.smux_incomplete_on_sample != idx
        return AS7341Reading(
            channels=channels,
            saturated=saturated,
            measurement_complete=meas_ok,
            smux_complete=smux_ok,
        )

    def close(self) -> None:
        self.closed = True


class SimulatedI2CBus:
    """Tracks connect/close lifecycle without opening /dev/i2c-*."""

    is_simulated: bool = True

    def __init__(self, addresses: Sequence[int] = (0x39, 0x57)) -> None:
        self._addresses = list(addresses)
        self.connected = False
        self.closed = False
        self.close_count = 0

    def connect(self) -> object:
        self.connected = True
        self.closed = False
        return self

    def scan(self) -> list[int]:
        return list(self._addresses)

    def close(self) -> None:
        self.connected = False
        self.closed = True
        self.close_count += 1
