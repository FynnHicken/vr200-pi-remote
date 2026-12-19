# vr200-pi-remote

Schlanke Web-Fernsteuerung mit **360°-LiDAR-Radar** und **9-Zonen-Ultraschall-Anzeige** für den **Vorwerk Kobold VR200** (und kompatibel mit VR100) — entwickelt für **Raspberry Pi Zero W / Zero 2 W** und macOS.

Läuft komplett **ohne externe `pip`-Pakete** (reines Python 3 + POSIX `termios`).

## Features
- **Remote-Steuerung:** Touch-D-Pad + Tastatur (`WASD` / Pfeiltasten, `Leertaste` = Stopp), Tempo & Distanz einstellbar, Sauger / Bürste / Seitenbürste / `Clean` / `Spot` / `Clean Stop`.
- **360°-LiDAR (`GetLDSScan`):** Live-Radar mit Drehzahl (Hz) und Fehlercode-Anzeige (`8050`, `8035`, ...). `LDS AN` startet den Auto-Scan direkt mit.
- **9-Zonen-Ultraschall (`GetAnalogSensors`):** Grafischer Front-Fächer für alle 9 `UltraSound*`-Werte (rot `< 20 cm`, gelb `< 50 cm`, grün `≥ 50 cm`). Erkennt `US_OFF` (`2147483647`).
- **Auto-Pause zum Laden:** Im `TestMode On` lädt der VR200 nicht. Nach 25 s Inaktivität (bei ausgeschaltetem LDS) schaltet das Tool automatisch `TestMode Off`, damit der Akku auf der Station weiterlädt.
- **Sicherheits-Watchdog:** Stoppt die Antriebsräder im `TestMode`, sobald ein Bumper auslöst oder ein Rad angehoben wird.
- **Demo-Modus:** Oberfläche lässt sich auch ohne angeschlossenen VR200 testen.

## Schnellstart (Raspberry Pi Zero W / macOS)

```bash
git clone https://github.com/FynnHicken/vr200-pi-remote.git
cd vr200-pi-remote
python3 server.py
```

Im Browser öffnen:
- Auf dem Mac/Pi selbst: `http://127.0.0.1:8080`
- Im lokalen WLAN vom Handy/Laptop: `http://<pi-ip>:8080`

Standard-Ports:
- Linux / Raspberry Pi: `/dev/ttyACM0` (Micro-USB-OTG-Adapter)
- macOS: `/dev/cu.usbmodem*`

## Autostart auf dem Raspberry Pi (systemd)

```bash
sudo cp vr200-pi.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now vr200-pi.service
```

*(Falls dein Benutzer nicht `pi` heißt oder das Repo woanders liegt, passe `User=` und `ExecStart=` in `vr200-pi.service` an.)*

## Dokumentation & Erkenntnisse

Gesammelte Protokoll- und Hardware-Notizen (TestMode/Laden, LiDAR `8050`/`8035`, Ultraschall `US_OFF`, VR100-Unterschiede, `Upload`-Syntax und `SW_2-1-9.bin`-Aufbau) findest du in [NOTES.md](NOTES.md).

## Sicherheitshinweis
Im `TestMode On` sind die internen Sicherheits-/Absturzabschaltungen der VR200-Firmware deaktiviert. Der Software-Watchdog über USB-Serial hat eine kleine Polling-Latenz (~1 s) und ersetzt keine echte Hardware-Abschaltung an Treppenkanten.
