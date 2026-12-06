# Raspberry Pi Zero W Desk Clock 

A Raspberry Pi Zero W desk clock that keeps accurate time with or without internet access.

Digital Clock unit with Radio Headend in the separate enclosure on top:
<img src="./docs/references/img/DigitalClock_RadioHeadend_Front.jpg" alt="DCF Clock and Radio Headend Front Panels" width="600" height="400">

## Purpose

- Shows time and date on a 0.96" OLED display.
- Synchronizes time from **NTP** (primary). It falls back to the **DCF77** radio time signal
  (77.5 kHz, Mainflingen, Germany) when NTP has been unavailable for more than 2 hours.
- Keeps time through power loss with a battery-backed **RTC**.
- A tricolor LED shows the current synchronization source; one button shuts the Pi down and wakes it.

```mermaid
flowchart LR
    NTP["NTP servers<br/>(Wi-Fi)"] -->|primary| SYS["Linux<br/>system clock"]
    DCF["DCF77 radio<br/>77.5 kHz"] -->|"fallback<br/>(NTP &gt; 2 h old)"| SYS
    RTC["DS3231 RTC<br/>(battery)"] -->|at boot| SYS
    SYS -->|kept updated| RTC
    SYS --> OLED["OLED display"]
```

| Sync LED (D4)   | Meaning                                                                                   |
|-----------------|-------------------------------------------------------------------------------------------|
| 🟢 GREEN        | NTP synchronized within the last 2 h                                                     |
| 🟠 ORANGE       | After boot: waiting for the first sync (up to 30 min)<br/>Later: DCF77 clock update      |
|                 | within the last 10 h, NTP unavailable                                                     |
| 🔴 RED          | No NTP or DCF77 sync within 30 min after boot, or NTP and DCF77 timeouts exceeded        |

An NTP sync turns the LED GREEN at any time; a DCF77 clock update without NTP turns it ORANGE,
including from RED.

## Hardware Platform

```mermaid
flowchart LR
    subgraph PI["Raspberry Pi Zero W"]
        I2C["I2C1<br/>GPIO2/3"]
        G22[GPIO22]
        G19[GPIO19 / GPIO26]
        G27[GPIO27]
        G17[GPIO17 + GPIO3]
    end
    I2C --- RTC["DS3231 RTC<br/>0x68"]
    I2C --- OLED["SSD1306 OLED<br/>128x64, 0x3C"]
    DCF["DCF77 receiver"] --> G22
    G19 --> D4["D4 sync LED<br/>red / green"]
    G27 --> D3["D3 Pi status LED"]
    SW1["SW1 button<br/>+ D1/D2 diodes"] --> G17
```

| Ref | Component                                    | Interface     |
|-----|----------------------------------------------|---------------|
| U1  | Raspberry Pi Zero W v1.1                     | -             |
| U2  | DS3231SN RTC HAT (pull-ups removed)          | I2C 0x68      |
| U3  | DFRobot DFR0650 OLED, SSD1306                | I2C 0x3C      |
| -   | General-purpose DCF77 receiver module        | GPIO22        |
| D3  | Pi status LED (on / SD activity / off)       | GPIO27        |
| D4  | Tricolor sync status LED                     | GPIO19, 26    |
| SW1 | Shutdown / wake button                       | GPIO17, GPIO3 |

Full wiring and pin allocation: [docs/specifications/HARDWARE.md](docs/specifications/HARDWARE.md)

Digital Clock Hardware Platform Circuit Diagram:

<img src="./docs/references/img/clock_schematics.png" alt="Digital Clock Circuit Diagram" width="600" height="500">

Radio Headend Circuit Diagram:

<img src="./docs/references/img/radioheadend_schematics.png" alt="Radio Headend Circuit Diagram" width="600" height="500">

Radio Headend implementation has been described in separate article under the link below:


[DCF Radio Headend](https://github.com/SP5GW/RF_DCF77)

Digital Clock Hardware Implementation:

<img src="./docs/references/img/DigitalClock_Internals.jpg" alt="Digital Clock Hardware Implementaiton" width="600" height="500">

Radio Headend Hardware Implementation:

<img src="./docs/references/img/RadioHeadEnd_Internals.jpg" alt="Radio Headend Hardware Implementation" width="600" height="500">

The radio receiver hardware SHALL be positioned at a sufficient distance (1.5-2m) from the digital clock to minimize electromagnetic interference (EMI).

## Software Architecture

Raspberry Pi OS Lite 32-bit. Three independent Python 3 systemd services. They never talk to
each other directly; they exchange information only through file timestamps and the system clock.

```mermaid
flowchart TB
    CONF[/"~/clock/clock.conf"/] -.->|settings| DCFS & LEDS & OLEDS

    subgraph OS["Raspberry Pi OS"]
        TSD[systemd-timesyncd]
        CLK[System clock]
        RTC[(DS3231 RTC)]
        TSD -->|sets| CLK
        CLK -->|11-min mode| RTC
    end

    TSD -->|touch| NTPF[/"/run/systemd/timesync/synchronized"/]

    DCFS["dcf77-time-decoder"] -->|reads mtime| NTPF
    DCFS -->|"sets (only when NTP unavailable)"| CLK
    DCFS -->|hwclock| RTC
    DCFS -->|touch| DCFF[/"~/clock/dcf77synchronized"/]
    DCFS -->|append| CSV[/"dcf77_frames_YYYY-MM.csv"/]

    LEDS["led-clock-sync-status"] -->|reads mtime| NTPF & DCFF
    LEDS --> D4((D4 LED))

    OLEDS["oled-clock-display"] -->|reads| CLK
    OLEDS --> OLED((OLED))
```

| Service                 | Script                                 | Responsibility                                                         |
|-------------------------|----------------------------------------|------------------------------------------------------------------------|
| `oled-clock-display`    | `src/clock_oled_display_service.py`    | Shows system time and date on the OLED                                 |
| `led-clock-sync-status` | `src/led_clock_sync_status_service.py` | Sets the D4 color from the NTP / DCF77 sync file timestamps            |
| `dcf77-time-decoder`    | `src/dcf77_time_decoder_service.py`    | Decodes DCF77; after 3 consecutive valid frames sets the clock and RTC when NTP is unavailable |

All services log to the systemd journal (`journalctl -u <service>`).

### Clock Status Command

Run `clockstatus` from the Raspberry Pi terminal to display the current clock status. The command also prints the same banner shown at SSH login.

The report includes the LED color meanings, the state of all three systemd services, the active time synchronization source (NTP or DCF77), the last successful synchronization times, the current local time, and useful file paths and diagnostic commands.

```bash
clockstatus
```

<img src="./docs/references/img/clockstatus_command_printout.png" alt="Example output of the clockstatus command" width="720">

### Configuration File

All settings of the three services are kept in one shared INI file,
`/home/admin/clock/clock.conf` (repository: [deploy/config/clock.conf](deploy/config/clock.conf)).

| Section             | Used by                                    | Main settings                                                    |
|---------------------|--------------------------------------------|------------------------------------------------------------------|
| `[ntp]`             | dcf77-time-decoder, led-clock-sync-status  | NTP timeout (2 h), NTP sync file                                 |
| `[dcf77]`           | dcf77-time-decoder, led-clock-sync-status  | GPIO pin and polarity, consecutive frames (3), DCF77 sync file, frame log |
| `[sync_status_led]` | led-clock-sync-status                      | LED GPIO pins, DCF77 timeout (10 h), boot timeout (30 min)       |
| `[oled_display]`    | oled-clock-display                         | I2C bus and address                                              |

- Every setting is required; there are no built-in defaults or environment variables.
- A missing or invalid setting is logged as an ERROR, and the service stops (exit code 2, no restart).
- Changes take effect after restarting the service (`sudo systemctl restart <service>`).
- `--config <file>` runs a service with another file for testing.

## Repository Layout

```text
src/                   service scripts
test/                  simulation and manual tests
deploy/                systemd units, clock.conf, SSH login banner, boot config
docs/BUILD.md          build, installation and configuration guide
docs/specifications/   HARDWARE.md, SOFTWARE.md, OLED_Display.md
```
