#!/usr/bin/env python3
"""
vr200-pi-remote — Schlanke Web-Fernsteuerung mit LiDAR- & Ultraschall-Anzeige
für Vorwerk Kobold VR200 (und VR100) auf Raspberry Pi Zero W / Zero 2 W / macOS.

Läuft komplett ohne externe pip-Abhängigkeiten (Python 3 Stdlib + POSIX termios).
"""

from __future__ import annotations

import glob
import json
import math
import os
import random
import select
import sys
import termios
import threading
import time
import tty
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
HOST = os.environ.get("VR200_HOST", "0.0.0.0")
PORT = int(os.environ.get("VR200_PORT", "8080"))
BAUD_RATE = 115200
END_MARKER = b"\x1a"  # Ctrl-Z

ULTRASOUND_KEYS = [
    "UltraSoundLeftLeft",
    "UltraSoundLeftCenter",
    "UltraSoundLeftRight",
    "UltraSoundCenterLeft",
    "UltraSoundCenterCenter",
    "UltraSoundCenterRight",
    "UltraSoundRightLeft",
    "UltraSoundRightCenter",
    "UltraSoundRightRight",
]
US_DISABLED_VALUE = 2147483647  # INT_MAX wenn US_OFF


def list_serial_ports() -> list[dict[str, str]]:
    """Findet serielle USB-Ports unter Linux (Raspberry Pi) und macOS."""
    patterns = [
        "/dev/ttyACM*",
        "/dev/ttyUSB*",
        "/dev/cu.usbmodem*",
        "/dev/cu.usbserial*",
    ]
    found: list[str] = []
    for pat in patterns:
        found.extend(sorted(glob.glob(pat)))
    seen = set()
    ports: list[dict[str, str]] = []
    for path in found:
        if path in seen:
            continue
        seen.add(path)
        ports.append({"device": path, "label": os.path.basename(path)})
    return ports


class PosixSerial:
    """Minimaler 115200 8N1 Serial-Wrapper über POSIX termios."""

    def __init__(self, device: str, baud: int = BAUD_RATE, timeout: float = 1.6) -> None:
        self.device = device
        self.timeout = timeout
        self.fd = os.open(device, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        attrs = termios.tcgetattr(self.fd)
        tty.setraw(self.fd)
        baud_const = getattr(termios, f"B{baud}", termios.B115200)
        attrs[4] = baud_const
        attrs[5] = baud_const
        attrs[2] &= ~(termios.CSIZE | termios.PARENB | termios.CSTOPB)
        attrs[2] |= termios.CS8 | termios.CREAD | termios.CLOCAL
        attrs[6][termios.VMIN] = 0
        attrs[6][termios.VTIME] = 0
        termios.tcsetattr(self.fd, termios.TCSANOW, attrs)
        termios.tcflush(self.fd, termios.TCIOFLUSH)

    def write(self, data: bytes) -> None:
        total = 0
        while total < len(data):
            total += os.write(self.fd, data[total:])

    def flush_input(self) -> None:
        termios.tcflush(self.fd, termios.TCIFLUSH)

    def read_until_ctrl_z(self, timeout: float | None = None) -> bytes:
        deadline = time.monotonic() + (timeout if timeout is not None else self.timeout)
        buf = bytearray()
        last_data = time.monotonic()
        while time.monotonic() < deadline:
            remaining = max(0.02, min(0.15, deadline - time.monotonic()))
            rlist, _, _ = select.select([self.fd], [], [], remaining)
            if rlist:
                chunk = os.read(self.fd, 4096)
                if chunk:
                    buf.extend(chunk)
                    last_data = time.monotonic()
                    if END_MARKER in chunk:
                        break
            elif buf and (time.monotonic() - last_data) > 0.25:
                break
        return bytes(buf)

    def close(self) -> None:
        try:
            os.close(self.fd)
        except OSError:
            pass


class VR200Simulator:
    """Einfacher Demo-Modus für Tests ohne angeschlossenen VR200."""

    def __init__(self) -> None:
        self.test_mode = False
        self.lds_on = False
        self.phase = 0.0

    def handle(self, cmd: str) -> str:
        parts = cmd.strip().split()
        if not parts:
            return ""
        name = parts[0].lower()

        if name == "testmode":
            self.test_mode = len(parts) > 1 and parts[1].lower() == "on"
            return f"TestMode: {'On' if self.test_mode else 'Off'}\r\n"

        if name == "setldsrotation":
            if not self.test_mode:
                return "Error: TestMode required\r\n"
            self.lds_on = len(parts) > 1 and parts[1].lower() == "on"
            return ""

        if name == "getcharger":
            return (
                "Label,Value\r\n"
                "FuelPercent,68\r\n"
                "ChargingActive," + ("0" if self.test_mode else "1") + "\r\n"
                "ChargingEnabled," + ("0" if self.test_mode else "1") + "\r\n"
                "OnReservedFuel,0\r\n"
                "EmptyFuel,0\r\n"
                "BatteryOverTemp,0\r\n"
                "BatteryFailure,0\r\n"
                "ExtPwrPresent,1\r\n"
                "BattTempCAvg,24\r\n"
                "VBattV,15.62\r\n"
                "VExtV,17.40\r\n"
            )

        if name == "getdigitalsensors":
            return (
                "Digital Sensor Name, Value\r\n"
                "SNSR_DUSTBIN_IS_IN,1\r\n"
                "SNSR_LEFT_WHEEL_EXTENDED,0\r\n"
                "SNSR_RIGHT_WHEEL_EXTENDED,0\r\n"
                "LSIDEBIT,0\r\n"
                "LFRONTBIT,0\r\n"
                "LLDSBIT,0\r\n"
                "RSIDEBIT,0\r\n"
                "RFRONTBIT,0\r\n"
                "RLDSBIT,0\r\n"
            )

        if name == "getanalogsensors":
            self.phase += 0.15
            rows = [
                "SensorName,Unit,Value",
                "BatteryVoltage,mV,15620,",
                "WallSensor,mm,112,",
                "DropSensorLeft,mm,0,",
                "DropSensorRight,mm,0,",
            ]
            for i, key in enumerate(ULTRASOUND_KEYS):
                val = int(420 + 260 * math.sin(self.phase + i * 0.6))
                rows.append(f"{key},mm,{max(60, val)},")
            return "\r\n".join(rows) + "\r\n"

        if name == "getldsscan":
            if not self.lds_on:
                return "AngleInDegrees,DistInMM,Intensity,ErrorCodeHEX\r\nROTATION_SPEED,0.00\r\n"
            self.phase += 0.08
            lines = ["AngleInDegrees,DistInMM,Intensity,ErrorCodeHEX"]
            for deg in range(360):
                rad = math.radians(deg)
                cx, sy = math.cos(rad), math.sin(rad)
                tx = 2200.0 / abs(cx) if abs(cx) > 1e-4 else 9999.0
                ty = 1650.0 / abs(sy) if abs(sy) > 1e-4 else 9999.0
                dist = min(tx, ty)
                ang = (deg - int(math.degrees(self.phase)) % 360) % 360
                if 32 <= ang <= 48:
                    dist = min(dist, 820)
                if 195 <= ang <= 212:
                    dist = min(dist, 1240)
                dist = max(0, int(dist + random.uniform(-12, 12)))
                intensity = max(120, min(2200, int(2050 - dist * 0.4 + random.uniform(-35, 35))))
                lines.append(f"{deg},{dist},{intensity},0")
            lines.append("ROTATION_SPEED,5.02")
            return "\r\n".join(lines) + "\r\n"

        if name == "geterr":
            return ""

        return "OK (SIM)\r\n"


class VR200Bridge:
    """Thread-sichere Brücke zum VR200 mit Auto-Pause (TestMode Off zum Laden)."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.port: str | None = None
        self.mode: str = "disconnected"  # disconnected | serial | demo
        self.test_mode: bool = False
        self.lds_rotation: bool = False
        self.auto_charge_idle_sec: int = 25
        self.last_motor_ts: float = 0.0
        self.safety_watchdog: bool = True
        self.last_safety_event: str = ""
        self._serial: PosixSerial | None = None
        self._sim = VR200Simulator()
        self.log: list[dict[str, str]] = []

    def _log(self, direction: str, text: str) -> None:
        self.log.append({"ts": time.strftime("%H:%M:%S"), "dir": direction, "text": text.strip()[:300]})
        if len(self.log) > 80:
            self.log = self.log[-80:]

    def status(self) -> dict[str, Any]:
        idle_left = None
        if self.test_mode and self.auto_charge_idle_sec > 0 and self.last_motor_ts > 0:
            idle_left = max(0, int(self.auto_charge_idle_sec - (time.monotonic() - self.last_motor_ts)))
        return {
            "connected": self.mode != "disconnected",
            "mode": self.mode,
            "port": self.port,
            "testMode": self.test_mode,
            "ldsRotation": self.lds_rotation,
            "autoChargeIdleSec": self.auto_charge_idle_sec,
            "idleLeftSec": idle_left,
            "safetyWatchdog": self.safety_watchdog,
            "lastSafetyEvent": self.last_safety_event,
            "ports": list_serial_ports(),
        }

    def connect(self, port: str | None = None, demo: bool = False) -> dict[str, Any]:
        with self.lock:
            self._close_locked()
            if demo:
                self.mode = "demo"
                self.port = "DEMO://VR200"
                self._sim = VR200Simulator()
                self._log("SYS", "Demo-Modus gestartet.")
                return self.status()

            if not port:
                ports = list_serial_ports()
                if not ports:
                    raise RuntimeError("Kein USB-Serial-Gerät gefunden (/dev/ttyACM*, /dev/cu.usbmodem*).")
                port = ports[0]["device"]

            self._serial = PosixSerial(port, BAUD_RATE, timeout=1.6)
            self.mode = "serial"
            self.port = port
            self.test_mode = False
            self.lds_rotation = False
            self._log("SYS", f"Verbunden mit {port} (115200 8N1).")
            return self.status()

    def _close_locked(self) -> None:
        if self._serial is not None:
            self._serial.close()
            self._serial = None
        self.mode = "disconnected"
        self.port = None
        self.test_mode = False
        self.lds_rotation = False
        self.last_motor_ts = 0.0

    def disconnect(self) -> dict[str, Any]:
        with self.lock:
            if self.mode != "disconnected" and self.test_mode:
                try:
                    self._send_raw_locked("TestMode Off", timeout=0.6)
                except Exception:
                    pass
            self._close_locked()
            self._log("SYS", "Verbindung getrennt.")
            return self.status()

    def _send_raw_locked(self, command: str, timeout: float = 1.6) -> str:
        cmd = command.strip()
        if not cmd:
            return ""
        if self.mode == "demo":
            resp = self._sim.handle(cmd)
        elif self.mode == "serial" and self._serial is not None:
            self._serial.flush_input()
            self._serial.write((cmd + "\n").encode("ascii", errors="ignore"))
            raw = self._serial.read_until_ctrl_z(timeout)
            resp = raw.replace(END_MARKER, b"").decode("utf-8", errors="replace")
            lines = resp.splitlines()
            if lines and lines[0].strip().lower() == cmd.lower():
                resp = "\n".join(lines[1:])
        else:
            raise RuntimeError("Nicht verbunden.")

        low = cmd.lower()
        if low == "testmode on":
            self.test_mode = True
            self.last_motor_ts = time.monotonic()
        elif low == "testmode off":
            self.test_mode = False
            self.lds_rotation = False
            self.last_motor_ts = 0.0
        elif low == "setldsrotation on":
            self.lds_rotation = True
            self.last_motor_ts = time.monotonic()
        elif low == "setldsrotation off":
            self.lds_rotation = False
        elif low.startswith("setmotor"):
            self.last_motor_ts = time.monotonic()
        return resp.strip()

    def send(self, command: str, log: bool = True, timeout: float = 1.6) -> str:
        with self.lock:
            if log:
                self._log("TX", command)
            resp = self._send_raw_locked(command, timeout=timeout)
            if log:
                summary = resp if len(resp) <= 260 else f"{resp[:180]} ... ({len(resp.splitlines())} Zeilen)"
                self._log("RX", summary or "(leer)")
            return resp

    def ensure_test_mode_and_send(self, command: str) -> str:
        with self.lock:
            if not self.test_mode:
                self._send_raw_locked("TestMode On", timeout=0.9)
                self._log("TX", "TestMode On (auto)")
            self._log("TX", command)
            resp = self._send_raw_locked(command)
            self._log("RX", resp or "(leer)")
            return resp

    def estop(self) -> None:
        with self.lock:
            self._log("SYS", "NOT-STOPP ausgelöst!")
            for c in (
                "SetMotor LWheelDisable RWheelDisable BrushDisable SideBrushDisable VacuumOff",
                "SetLDSRotation Off",
                "Clean Stop",
            ):
                try:
                    self._send_raw_locked(c, timeout=0.7)
                except Exception:
                    pass
            self.lds_rotation = False

    def check_idle_and_safety(self, digital: dict[str, str]) -> None:
        with self.lock:
            if not self.test_mode:
                return

            # Software-Sicherheits-Stopp bei Bumper oder angehobenem Rad
            if self.safety_watchdog:
                triggers = [
                    k
                    for k in (
                        "SNSR_LEFT_WHEEL_EXTENDED",
                        "SNSR_RIGHT_WHEEL_EXTENDED",
                        "LSIDEBIT",
                        "LFRONTBIT",
                        "LLDSBIT",
                        "RSIDEBIT",
                        "RFRONTBIT",
                        "RLDSBIT",
                    )
                    if digital.get(k) == "1"
                ]
                if triggers:
                    self.last_safety_event = f"{time.strftime('%H:%M:%S')}: Stopp ({', '.join(triggers)})"
                    self._log("SYS", f"Watchdog {self.last_safety_event}")
                    try:
                        self._send_raw_locked("SetMotor LWheelDisable RWheelDisable", timeout=0.5)
                    except Exception:
                        pass

            # Auto-Pause: TestMode Off nach Inaktivität, damit VR200 auf der Station weiterlädt
            if (
                self.auto_charge_idle_sec > 0
                and not self.lds_rotation
                and self.last_motor_ts > 0
                and (time.monotonic() - self.last_motor_ts) >= self.auto_charge_idle_sec
            ):
                try:
                    self._send_raw_locked("TestMode Off", timeout=0.7)
                    self._log("SYS", "Auto-Pause: TestMode Off (Laden wieder aktiv).")
                except Exception:
                    pass


BRIDGE = VR200Bridge()


def parse_kv(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or "," not in line:
            continue
        parts = [p.strip() for p in line.split(",")]
        key = parts[0]
        if key.lower() in ("label", "sensorname", "digital sensor name"):
            continue
        if len(parts) == 2:
            out[key] = parts[1]
        elif len(parts) >= 3:
            out[key] = parts[2]
    return out


def parse_lds(text: str) -> dict[str, Any]:
    points: list[list[int]] = []
    errors: dict[str, int] = {}
    hz = 0.0
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.upper().startswith("ROTATION_SPEED"):
            try:
                hz = float(line.split(",")[-1].strip())
            except ValueError:
                pass
            continue
        if line.startswith("AngleInDegrees"):
            continue
        parts = line.split(",")
        if len(parts) >= 4:
            try:
                ang = int(parts[0])
                dist = int(parts[1])
                inten = int(parts[2])
                err_hex = parts[3].strip().upper()
                err = int(err_hex, 16)
                errors[err_hex] = errors.get(err_hex, 0) + 1
                points.append([ang, dist, inten, err])
            except ValueError:
                continue
    return {"hz": hz, "points": points, "errors": errors}


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, directory=str(STATIC_DIR), **kwargs)

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _json(self, payload: Any, status: int = 200) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _body(self) -> dict[str, Any]:
        n = int(self.headers.get("Content-Length", "0"))
        if n <= 0:
            return {}
        return json.loads(self.rfile.read(n).decode("utf-8"))

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/api/status":
            self._json(BRIDGE.status())
            return

        if path == "/api/log":
            self._json({"log": BRIDGE.log})
            return

        if path == "/api/telemetry":
            try:
                charger = parse_kv(BRIDGE.send("GetCharger", log=False))
                analog = parse_kv(BRIDGE.send("GetAnalogSensors", log=False))
                digital = parse_kv(BRIDGE.send("GetDigitalSensors", log=False))
                BRIDGE.check_idle_and_safety(digital)

                ultrasound = []
                us_active = False
                for key in ULTRASOUND_KEYS:
                    raw = analog.get(key)
                    val: int | None = None
                    if raw is not None:
                        try:
                            n = int(raw)
                            if 0 <= n < US_DISABLED_VALUE:
                                val = n
                                us_active = True
                        except ValueError:
                            pass
                    ultrasound.append({"key": key.replace("UltraSound", ""), "mm": val})

                self._json(
                    {
                        "status": BRIDGE.status(),
                        "charger": charger,
                        "analog": analog,
                        "digital": digital,
                        "ultrasound": ultrasound,
                        "ultrasoundActive": us_active,
                    }
                )
            except Exception as exc:
                self._json({"error": str(exc), "status": BRIDGE.status()}, status=HTTPStatus.BAD_REQUEST)
            return

        if path == "/api/lds":
            try:
                raw = BRIDGE.send("GetLDSScan", log=False, timeout=2.2)
                self._json(parse_lds(raw))
            except Exception as exc:
                self._json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            return

        if path == "/":
            self.path = "/index.html"
        super().do_GET()

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        try:
            body = self._body()
        except Exception:
            self._json({"error": "Ungültiges JSON"}, status=HTTPStatus.BAD_REQUEST)
            return

        try:
            if path == "/api/connect":
                self._json(BRIDGE.connect(port=body.get("port"), demo=bool(body.get("demo", False))))
                return

            if path == "/api/disconnect":
                self._json(BRIDGE.disconnect())
                return

            if path == "/api/settings":
                if "autoChargeIdleSec" in body:
                    BRIDGE.auto_charge_idle_sec = max(0, int(body["autoChargeIdleSec"]))
                if "safetyWatchdog" in body:
                    BRIDGE.safety_watchdog = bool(body["safetyWatchdog"])
                self._json(BRIDGE.status())
                return

            if path == "/api/command":
                cmd = str(body.get("command", "")).strip()
                auto_tm = bool(body.get("autoTestMode", False))
                if not cmd:
                    self._json({"error": "Kein Befehl"}, status=HTTPStatus.BAD_REQUEST)
                    return
                resp = BRIDGE.ensure_test_mode_and_send(cmd) if auto_tm else BRIDGE.send(cmd, log=True)
                self._json({"command": cmd, "response": resp, "status": BRIDGE.status()})
                return

            if path == "/api/estop":
                BRIDGE.estop()
                self._json({"ok": True, "status": BRIDGE.status()})
                return

            self._json({"error": "Unbekannter Endpunkt"}, status=HTTPStatus.NOT_FOUND)
        except Exception as exc:
            self._json({"error": str(exc), "status": BRIDGE.status()}, status=HTTPStatus.BAD_REQUEST)


def main() -> None:
    STATIC_DIR.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"vr200-pi-remote läuft auf http://{HOST}:{PORT}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nBeende...")
    finally:
        BRIDGE.disconnect()
        server.server_close()


if __name__ == "__main__":
    main()
