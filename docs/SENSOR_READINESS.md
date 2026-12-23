# HemoPi Sensor Readiness, Acquisition Architecture & Hardware Acceptance

## 1. Sensor Architecture & Data Flow

```text
Physical Hardware (Raspberry Pi 3 / 4)
  ├── I2C Bus 1 (/dev/i2c-1)
  │     ├── MAX30102 PPG Sensor (@ 0x57)
  │     └── AS7341 11-Channel Spectral Sensor (@ 0x39)
  │
  ▼
Hardware Drivers
  ├── MAX30102Sensor: 18-bit ADC, 100 Hz SpO2 mode, FIFO pointer tracking & overflow counter clearing
  └── AS7341Sensor: Adafruit Blinka primary driver & SMUX 20-byte direct fallback
  │
  ▼
SensorManager
  ├── self_test(): Verifies part ID, register handshake, and live frame acquisition
  ├── wait_for_finger(): Bounded polling of IR DC amplitude against configurable threshold
  └── collect(): Bundles synchronized UnifiedSample with overflow, freshness, and completion flags
  │
  ▼
Quality Gate & Validators
  ├── MAX30102Validator: Checks ADC limits, non-numeric values, finger presence, and FIFO overflow
  ├── AS7341Validator: Checks all 8 channels (415-680nm), ADC limits, AVALID/SMUX completion, saturation
  └── SessionValidator: Rejects sessions with invalid sample ratios > 35% or sample counts < minimum
  │
  ▼
DeviceController & Storage
  ├── Writes valid CSV data only when session acceptance passes
  └── Saves rejection histograms and diagnostics for every session
```

---

## 2. MAX30102 Configuration & Acquisition Behavior

- **I2C Address**: `0x57`
- **Operating Mode**: SpO2 mode (Red LED1 + IR LED2, `MODE_CONFIG = 0x03`).
- **Sample Rate & ADC Resolution**: 100 samples/sec, 411 us pulse width (18-bit resolution, `SPO2_CONFIG = 0x27`).
- **LED Currents**: 7.2 mA nominal (`LED1_PA = 0x24`, `LED2_PA = 0x24`).
- **FIFO Handling**:
  - Unread sample count computed as `(FIFO_WR_PTR - FIFO_RD_PTR) & 0x1F`.
  - Samples are only flagged `fresh=True` when unread FIFO frames exist.
  - Bounded timeout (default 0.5s) prevents indefinite blocking; if the FIFO is empty after timeout, the previous reading is returned with `fresh=False`.
  - Overflow counter `OVF_COUNTER (0x05)` is explicitly inspected and reset to `0x00`. Any overflow event is propagated to `UnifiedSample.max30102_overflow_count` and triggers `MAX30102_FIFO_OVERFLOW` in the validator.
  - Shutdown on close: Sets `MODE_CONFIG` bit 7 (`0x80`) to disable LEDs and enter power-save mode.

---

## 3. AS7341 Channel Mapping & Measurement Timing

- **I2C Address**: `0x39`
- **Channel Mapping (F1 to F8)**:
  - F1 (415 nm) -> Channel "415"
  - F2 (445 nm) -> Channel "445"
  - F3 (480 nm) -> Channel "480"
  - F4 (515 nm) -> Channel "515"
  - F5 (555 nm) -> Channel "555"
  - F6 (590 nm) -> Channel "590"
  - F7 (630 nm) -> Channel "630"
  - F8 (680 nm) -> Channel "680"
- **Dual Driver Compatibility**:
  - Primary: `adafruit-circuitpython-as7341==1.2.27` via `busio.I2C`. Maps `all_channels[0..7]` directly to F1..F8.
  - Fallback: Direct 20-byte SMUX RAM programming across Bank 1 and Bank 2 via `smbus2`.
- **Integration Timing & Gain**:
  - Default production setting: 200 ms integration time (`ATIME = 100`, `ASTEP = 999`), 128x gain (`CFG1 = 0x08`).
  - Validation guards: Rejects non-positive integration times and unsupported gain multipliers.
  - Polling: Bounded checks on `SMUXEN` (CFG6) and `AVALID` (STATUS2 bit 6). If timeouts occur, raises `HardwareError` instead of returning zero-filled readings.
  - Saturation: Flagged when any spectral channel exceeds `0xFFF0` (65,520 counts).

---

## 4. How Failures Are Handled

| Failure Mode | Detection Point | Handling & Result |
|---|---|---|
| **Empty FIFO / Stale Data** | `MAX30102Sensor.read_sample_reading` | Flags `fresh=False`. Triggers `MAX30102_STALE_DATA` warning if repeated. |
| **FIFO Overflow** | `REG_OVF_COUNTER > 0` | Resets register, logs count, triggers `MAX30102_FIFO_OVERFLOW` rejection code. |
| **Finger Removed** | `ir < finger_threshold` | Triggers `MAX30102_NO_FINGER`. Sample rejected. |
| **Spectral Saturation** | Channel raw ADC $\ge$ 65,520 | Flags `saturated=True`. Triggers `AS7341_SATURATION`. Sample rejected. |
| **Incomplete SMUX / AVALID**| Polling timeout | Raises `HardwareError`. No partial or fake readings stored. |
| **Session Quality Failure** | Valid sample ratio < 65% | Rejects session with `SignalQualityError`. Diagnostic JSON written; valid CSV withheld. |

---

## 5. Automated Tests

Run the complete software test suite:
```bash
# Run all unit, driver, validator, and backend tests (87 tests)
python -m pytest tests backend/tests -v

# Run Flutter mobile client tests (8 tests)
cd hemopi_app
flutter test
```

---

## 6. Raspberry Pi Hardware Acceptance Procedure

When physically testing on the Raspberry Pi:

1. **Verify I2C Peripheral Presence:**
   ```bash
   sudo i2cdetect -y 1
   # Must show: 0x39 (AS7341) and 0x57 (MAX30102)
   ```

2. **Run AS7341 Physical Preflight Check:**
   ```bash
   python -m validation.as7341.device_check
   # Verifies Adafruit driver 1.2.27 and physical ACK response
   ```

3. **Run Sensor Self-Test Script:**
   ```bash
   python -c "
   from hardware.i2c_bus import I2CBus
   from hardware.max30102 import MAX30102Sensor
   from hardware.as7341 import AS7341Sensor
   from hardware.sensor_manager import SensorManager

   bus = I2CBus(1).connect()
   mgr = SensorManager(MAX30102Sensor(bus), AS7341Sensor(bus))
   status, msg = mgr.self_test()
   print('Self Test:', status.value, msg)
   "
   ```

4. **Verify Live PPG Draining:**
   ```bash
   python -c "
   from hardware.i2c_bus import I2CBus
   from hardware.max30102 import MAX30102Sensor
   import time

   bus = I2CBus(1).connect()
   sensor = MAX30102Sensor(bus)
   sensor.initialize()
   print('Place finger on MAX30102...')
   for _ in range(10):
       sample = sensor.read_sample_reading()
       print(f'Red: {sample.red}, IR: {sample.ir}, Fresh: {sample.fresh}, Finger: {sample.finger_detected}, Overflow: {sample.overflow_count}')
       time.sleep(0.05)
   sensor.close()
   "
   ```

---

## 7. Known Limitations & Scientific Clarity

- **Communication $\neq$ Clinical Accuracy**: Verified I2C communication and raw ADC readings do **not** imply accurate hemoglobin concentration estimation.
- **Optical Calibration Required**: The AS7341 optical path must undergo dark baseline and reference illumination calibration before clinical research validity can be claimed.
- **Waveform Extraction**: PPG readings confirm optical blood volume change; heart rate and SpO2 accuracy require validated DSP peak detection and clinical pulse calibration.
