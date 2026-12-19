# Vorwerk VR200 / VR100 — Technische Erkenntnisse & Protokoll-Notizen

Gesammelte Praxisergebnisse aus Tests an zwei **VR200** und einem **VR100** über USB-Serial.

## 1. Serielle Schnittstelle

- **Parameter:** `115200 8N1`, Zeilenende `\n`, Antwortende `0x1A` (`Ctrl-Z`).
- **Gerätepfade:**
  - Linux / Raspberry Pi: `/dev/ttyACM*` (per Micro-USB-OTG-Adapter)
  - macOS: `/dev/cu.usbmodem*`
- **Hardware-Anschlüsse:**
  - **VR200:** Micro-USB-B (unter der Abdeckung / Gummiabdeckung)
  - **VR100:** Mini-USB-B (Rückseite / Ladestations-Seite)
- **Hinweis:** Echtes Datenkabel verwenden (viele Ladekabel haben keine Datenleitungen); Gerät muss eingeschaltet sein.

## 2. `TestMode` & Ladeverhalten

- Im **`TestMode On`** deaktiviert die VR200-Firmware das Laden fest (`ChargingEnabled = 0`, `ChargingActive = 0`), auch wenn Netzteil-/Stationsspannung anliegt (`ExtPwrPresent = 1`, ca. `17–18 V`).
- In der `Help`-Ausgabe (Firmware `2.1.4.10.85825`) existiert **kein** Befehl, um das Laden im Testmodus zu erzwingen (`SetSystemMode` kennt nur `Shutdown`, `Hibernate`, `Standby`, `PowerCycle`).
- **Praktischer Workaround:** Für Pausen / auf der Station `TestMode Off` senden (das Original-Mainboard lädt dann sofort weiter). Genau das übernimmt die **Auto-Pause** in `server.py`.
- Bei niedrigem Akkustand (`OnReservedFuel = 1`, z. B. `< 13.5 V`) bricht die Spannung unter Motorlast (`SetMotor VacuumOn`) schnell ein und der Saugmotor schaltet vorzeitig ab.

## 3. LiDAR / LDS (`GetLDSScan`)

- `SetLDSRotation On` liefert oft **keine Textantwort** (leeres RX), startet den Motor aber sofort.
- **Aufwärmphase:** In den ersten ~`2 s` dreht der Turm auf ca. `5.58 Hz` hoch und liefert `0 mm` mit ErrorCode `8050`.
- Danach regelt er sich auf die Soll-Drehzahl von **`5.02 Hz`** ein und liefert gültige Punkte (`ErrorCode = 0`).
- ErrorCode `8035` steht für kein ausreichendes Echo / außerhalb der Reichweite bzw. verdeckte Sicht.
- Bei Kamera-/Pi-Montage unbedingt **unterhalb oder oberhalb** der Laser-Ebene bleiben, damit kein Schatten in den 360°-Scan fällt.

## 4. Sensoren & Sicherheit im `TestMode`

- Die automatischen Abschaltungen der Firmware sind im `TestMode On` deaktiviert, aber **alle Sensoren bleiben live auslesbar**:
  - **Digital (`GetDigitalSensors`):** Bumper (`LSIDEBIT`, `LFRONTBIT`, `LLDSBIT`, `RSIDEBIT`, `RFRONTBIT`, `RLDSBIT`), Räder angehoben (`SNSR_LEFT_WHEEL_EXTENDED`, `SNSR_RIGHT_WHEEL_EXTENDED`), Staubbehälter (`SNSR_DUSTBIN_IS_IN`).
  - **Analog (`GetAnalogSensors`):** `BatteryVoltage`, `BatteryCurrent`, `WallSensor`, `DropSensorLeft`, `DropSensorRight`, `RightWheelDropSensor` sowie 9× `UltraSound*` (`LeftLeft` bis `RightRight`).
  - **IMU (`GetAccel`):** `PitchInDegrees`, `RollInDegrees`, `X/Y/ZInG`.
  - **Akku (`GetCharger`):** `FuelPercent`, `VBattV`, `VExtV`, `ChargingActive`, `ChargingEnabled`, `OnReservedFuel`, `EmptyFuel`, `BattTempCAvg`.
- **Ultraschall (`US_ON` / `US_OFF`):** Je nach Gerät/Konfiguration kann der Ultraschall deaktiviert sein (`Ultrasonic Sensor Mode: US_OFF` in `GetVersion`). Dann liefern alle 9 `UltraSound*`-Werte `2147483647` (`INT_MAX`).
- **Staubbehälter-Sensor:** `SNSR_DUSTBIN_IS_IN` kann `0` melden, wenn der Deckel offen steht oder der Mikroschalter/Kontakt im Schacht nicht gedrückt wird.

## 5. VR100-Besonderheiten

- Nutzt im Wesentlichen dasselbe serielle `115200 8N1`-Protokoll wie der VR200 (getestet mit Software `3.2.18755`, MainBoard `7.1`).
- Besitzt unten **zwei Li-Ion-Akkupacks** (zwei Thermistoren: `ThermistorPresent[0]` und `[1]`).
- Ein stark abgesackter `VBattV`-Wert (z. B. `0.28 V` bei `ChargingActive = 0`, `lithiumChargeEnabled = 0` trotz `VExtV = 18.22 V`) deutet auf Kontakt-/Steckerproblem oder abgeschaltetes/tiefentladenes BMS hin.

## 6. Firmware, `Upload`-Befehl & Custom Firmware

### `Upload`-Befehl (VR200)
`Help Upload` liefert nur:
```text
Upload - Uploads new program to the robot.
```
Durch gefahrlose Option-Probes (ohne `size > 0`) ermittelt:
- `Upload` ohne Argumente:
  ```text
  Illegal upload command: must specify code, sound, LDS or bootloader.
  ```
- Erkannte Optionen bei `Upload code`: **`size`** (`You must provide a valid size.`) und **`reboot`**.
- Abgelehnte Test-Optionen (`Unrecognized Option`): `length`, `read`, `write`, `crc`, `checksum`, `verify`, `addr`, `offset`, `save`, `force`, `quiet`, `debug`, `test`, `md5`, `sha`, `sha256`, `flash`, `ram`, `bin`, `hex`, `name`, `file`, `version`, `header`, `raw`, `chunk`, `block`, `xmodem`, `ymodem`, `zmodem`.
- Ermittelte Syntax (soweit verifiziert):
  ```text
  Upload <code|sound|LDS|bootloader> size <bytes> [reboot]
  ```
- Ein vollständiges Image (~`12.66 MB`) würde bei `115200` Baud allein ~**18–20 Minuten** benötigen.

### Container-Aufbau `SW_2-1-9.bin` (Version `2.1.9.14`)
- Größe: `12,658,588` Bytes (`0xc1279c`), SHA-256: `9f2d78fcc15a4c6ce24693320eb6bf5a4ef997e4dafd84f3b42c9f15f635cac5`
- Aufbau in `01 02 03 04`-Chunks:
  - `0x0000000` (Typ `1`, `0x100` B): Versions-Header (`2.1.9.14`)
  - `0x0000114` (Typ `3`, `0xb0` B): Zielgeräte-Metadaten (`VR200,VR200Connected`)
  - `0x00001d8` (Typ `6`, `0x180` B): Signatur-/Header-Block
  - `0x000036c` (Typ `4`, `8.44 MB`): Haupt-Payload (`ISW_SIGINFO_ROM_PKC`, Entropie `8.000`)
  - `0x080d2d4` (Typ `8`, `4.22 MB`): Zweiter Datenblock (Entropie `7.996`)
  - `0x0c12788` (Typ `7`, `0` B): Footer-Marker
- **Custom Firmware / Valetudo:** Nicht verfügbar. Der Marker `ISW_SIGINFO_ROM_PKC` und die Entropie `8.000` zeigen, dass das Image signiert und stark komprimiert/verschlüsselt ist.
- **Offizieller Update-Weg:** `RobotData`-Ordner ins Hauptverzeichnis eines **FAT32-USB-Sticks** → per Micro-USB-OTG-Adapter an den VR200 → Display: **Einstellungen → Software Update**. (Downgrade auf ältere Versionen laut Vorwerk in der Regel nicht möglich.)

## 7. Warum kein Mainboard-Ersatz durch einen Raspberry Pi Pico?

Ein direkter Ersatz des VR200-Mainboards durch einen Pico wäre sehr aufwendig (H-Brücken + Encoder, BLDC-Saugregler, Bürsten-/LDS-Treiber, 4S-Li-Ion-BMS/Ladeelektronik, Sensorik und fehlende SLAM-Rechenleistung). Deutlich einfacher und sicherer ist es, das **Original-Mainboard beizubehalten** und einen **Raspberry Pi Zero W / Zero 2 W** per USB-Serial davorzuhängen.
