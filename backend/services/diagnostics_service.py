import json
import os
from datetime import datetime
from backend.config import DATA_DIR
from backend.services.device_service import DeviceBackendService
from backend.services.session_service import SessionBackendService


class DiagnosticsBackendService:
    @staticmethod
    def get_diagnostics_summary() -> dict:
        sensors = DeviceBackendService.get_sensor_health_info()
        live_addrs = DeviceBackendService._probe_i2c_bus()
        i2c_bus_ok = len(live_addrs) > 0

        max_ok = bool(sensors["max30102"]["present"] and sensors["max30102"]["detected"])
        as_ok = bool(sensors["as7341"]["present"] and sensors["as7341"]["detected"])
        as_ready = bool(sensors["as7341"]["research_ready"])
        max_ready = bool(sensors["max30102"]["research_ready"])
        acquisition_ready = as_ready and max_ready
        storage_ok = os.path.isdir(DATA_DIR) and os.access(DATA_DIR, os.W_OK)

        sessions = SessionBackendService.get_all_sessions()
        rejected_total = sum(int(s.get("rejected_count", 0) or 0) for s in sessions)

        rejection_reasons = []
        if not i2c_bus_ok:
            rejection_reasons.append("I2C_BUS_UNAVAILABLE")
        if not as_ok:
            rejection_reasons.append("AS7341_NOT_DETECTED")
        elif not as_ready:
            rejection_reasons.append("AS7341_PHYSICAL_VALIDATION_PENDING")
        if not max_ok:
            rejection_reasons.append("MAX30102_NOT_DETECTED")
        elif not max_ready:
            rejection_reasons.append("MAX30102_PHYSICAL_VALIDATION_PENDING")
        if not storage_ok:
            rejection_reasons.append("STORAGE_NOT_WRITABLE")

        recent_error = (
            None
            if acquisition_ready
            else (
                "I2C bus unavailable or no sensors detected."
                if not i2c_bus_ok
                else "Sensors detected but physical validation sign-off is pending before research acquisition."
            )
        )

        return {
            "last_run_timestamp": datetime.now().isoformat(),
            "i2c_bus_ok": i2c_bus_ok,
            "i2c_addresses": live_addrs,
            "max30102_ok": max_ok,
            "as7341_ok": as_ok,
            "storage_ok": storage_ok,
            "acquisition_ready": acquisition_ready,
            "rejected_measurements_count": rejected_total,
            "rejection_reasons": rejection_reasons,
            "recent_error": recent_error,
        }

    @staticmethod
    def get_session_diagnostics(session_id: str) -> dict:
        session = SessionBackendService.get_session(session_id)
        if not session:
            return None

        rejection_codes = []
        diag_path = session.get("diagnostic_file")
        if diag_path and os.path.exists(diag_path):
            try:
                with open(diag_path, "r", encoding="utf-8") as df:
                    payload = json.load(df)
                hist = payload.get("rejection_histogram", {})
                if isinstance(hist, dict):
                    rejection_codes = sorted(hist.keys())
            except Exception:
                rejection_codes = []

        return {
            "session_id": session["session_id"],
            "patient_id": session["patient_id"],
            "timestamp": session["timestamp"],
            "attempted_samples": session.get("sample_count", 0),
            "valid_samples": session.get("valid_count", 0),
            "rejected_samples": session.get("rejected_count", 0),
            "rejection_codes": rejection_codes,
            "session_status": session.get("status", "UNKNOWN"),
        }
