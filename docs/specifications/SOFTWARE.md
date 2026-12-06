# Software Specification

**Project:** Raspberry Pi Zero W Clock  
**Revision:** 0.4  
**Status:** Draft; depends on unverified button circuit in `HARDWARE.md`

## 1. Scope and Platform

This document specifies the software for the Rasperry Pi Zero based real time clock, which synchronize its time with ntp service which is its primary synchronization source and DCF-77 signal, which can be used only when ntp service is not available.
The clock is based on hardware platform described in `HARDWARE.md`.

- Target: Raspberry Pi Zero W v1.1 running Raspberry Pi OS Lite **32-bit**.
- Application: Python 3 process managed by `systemd`.
- HW platform as specified in HARDWARE.md

## 3. Software Architecture

Three Python 3 processes forming the applicatin are:

- oled-clock-display.service / oled_clock_display_service.py 
- led-clock-sync-status.service / led_clock_sync_status_service.py
- dcf77-time-decoder.service / dcf77_time_decoder_service.py

oled-clock-display.service is responsible for displaying Pi system clock. 

led-clock-sync-status.service is responsible for showing showing system clock synchronization status and its latest source 
(ntp or dcf77).

dcf77-time-decoder.service is responsible for decoding dcf77 signal and updating system clock with valid time if primary 
synchronisation source (ntp) is not available.

## 4. Main Software Requirements

### General Requirements

#### SW-GENERAL-001: Application programming language

All three application processes SHALL be written in Python 3.

#### SW-GENERAL-002: Code Readability and Maintainability

The application source code SHALL follow these principles:

- Use simple, straightforward syntax suitable for a junior software developer to understand and maintain.
- Prefer clear, explicit implementations over complex or highly optimized solutions.
- Keep functions short, focused, and concise, with a single clearly defined responsibility.
- Use meaningful and descriptive names for variables, functions, and classes.
- Provide clear comments explaining non-obvious logic, design decisions, and assumptions.
- Avoid unnecessary abstractions, advanced language features, and overly complex design patterns.
- Follow established Python coding conventions (PEP 8) and use docstrings for functions, classes, and modules where appropriate.
- Minimize code duplication without introducing unnecessary complexity.

#### SW-GENERAL-003: Systemd-based Process Management

All three application processes SHALL execute as systemd services.

#### SW-GENERAL-004: Application interprocess communication

Application processes SHALL not communicate directly with each other. All information exchange SHALL be performed exclusively through 
operating system interfaces or filesystem operations.

#### SW-GENERAL-005: Configuration File

All configurable settings of the three application processes SHALL be stored in a single shared
configuration file `/home/admin/clock/clock.conf` (repository: `deploy/config/clock.conf`).

- The file SHALL use INI format with one section per area: `[ntp]`, `[dcf77]`, `[sync_status_led]`
  and `[oled_display]`. A setting used by several processes SHALL be defined only once.
- Times SHALL be given in seconds and GPIO numbers in BCM numbering.
- Application processes SHALL NOT use environment variables or built-in default values for settings.
- Every setting SHALL be required. If the file or a setting is missing or invalid, the process SHALL
  log an ERROR identifying the file, section and setting, and exit with code 2. The systemd unit
  SHALL NOT restart the process after exit code 2 (`RestartPreventExitStatus=2`).
- Each process SHALL read the file at startup; a change takes effect after the process is restarted.
- Each process SHALL accept `--config <file>` to use another configuration file for testing.

### Time Initialization and Synchronization

### DCF-77 Signal Decoding


#### SW-TIME-001: Offline Time Initialization

The Operating System SHALL initialize the system clock from the hardware RTC during startup when valid RTC time is available.

#### SW-TIME-002: Network Time Synchronization

The Operating System SHALL synchronize its system clock using NTP as the primary time source whenever NTP synchronization is available.

The `dcf77-time-decoder.service` SHALL monitor NTP synchronization status by comparing the modification timestamp (`mtime`) of `/run/systemd/timesync/synchronized` with the current system time.

If the file does not exist or its modification timestamp is older than the configurable timeout `ntp_sync_timeout` (`[ntp]`, default: 7200 s = 2 hours), NTP synchronization SHALL be considered unavailable.

When NTP synchronization is considered unavailable, `dcf77-time-decoder.service` SHALL assume the role of the active time synchronization source until NTP synchronization is restored.

While acting as the active time synchronization source, `dcf77-time-decoder.service` SHALL:

- Update the operating system's system clock whenever a trusted DCF77 time is received (see SW-TIME-005).
- Create or update the modification timestamp (`mtime`) of `~/clock/dcf77synchronized` after each successful system clock update.

When NTP synchronization is restored, `dcf77-time-decoder.service` SHALL cease updating the system clock and return time synchronization control to NTP.

#### SW-TIME-003: Time Synchronization Status Indication

Tricolor D4 LED SHALL indicate the system time synchronization status using the following colors:

**GREEN — NTP synchronization available**

D4 LED SHALL turn green when the last successful NTP synchronization occurred within the configurable `ntp_sync_timeout` (`[ntp]`, default: 7200 s = 2 hours).

**ORANGE — NTP synchronization unavailable, DCF77 fallback active**

D4 LED SHALL turn orange when NTP synchronization is unavailable and either of the following conditions is satisfied:

- A successful DCF77 system clock synchronization occurred within the configurable `dcf77_sync_timeout` (`[sync_status_led]`, default: 36000 s = 10 hours).
- No successful DCF77 synchronization has occurred since NTP became unavailable, but less than `dcf77_sync_timeout` has elapsed since NTP was declared unavailable.

Each successful DCF77 system clock synchronization SHALL reset the DCF77 synchronization timeout.

**RED — Time synchronization unavailable**

D4 LED SHALL turn red when NTP synchronization is unavailable and neither of the conditions for the ORANGE state is satisfied.

**Startup behavior**

After system startup, D4 LED SHALL turn orange while waiting for the first successful time synchronization.

If neither NTP nor DCF77 synchronization occurs within the configurable `ntp_sync_boot` timeout (`[sync_status_led]`, default: 1800 s = 30 minutes) after startup, D4 LED SHALL turn red.

**Synchronization recovery**

- When valid NTP synchronization is restored, D4 LED SHALL turn green.
- When valid DCF77 synchronization occurs while NTP is unavailable, D4 LED SHALL turn orange, including recovery from the RED state.

**LED state priority**

If multiple conditions are satisfied simultaneously, the following priority SHALL apply:

1. GREEN — valid NTP synchronization.
2. RED — synchronization timeout exceeded.
3. ORANGE — DCF77 fallback or synchronization acquisition in progress.


#### SW-TIME-004: RTC Synchronization

The hardware RTC SHALL be updated with the synchronized system time. Who updates it depends on the
active time synchronization source:

- **NTP active:** The Operating System SHALL update the hardware RTC. The kernel's 11-minute mode
  (`CONFIG_RTC_SYSTOHC`) copies the system time to `rtc0` approximately every 11 minutes while
  `systemd-timesyncd` keeps the kernel clock marked as synchronized.
- **DCF77 active:** `dcf77-time-decoder.service` SHALL write the system time to the hardware RTC
  (`hwclock --systohc --utc`) after each successful system clock update from a trusted DCF77 time
  (see SW-TIME-005).

Rationale: setting the system clock directly (as `dcf77-time-decoder.service` does) marks the kernel
clock as unsynchronized, which disables the kernel's 11-minute mode. Without an explicit write, the
RTC would not be updated while DCF77 is the active synchronization source.

The hardware RTC SHALL store time in UTC.

#### SW-TIME-005: DCF77 Time Validation

A decoded DCF77 frame SHALL be considered **valid** only when all of the following are true:

- The frame contains exactly 59 bits.
- The start-of-time bit (bit 20) is 1.
- All three even-parity checks pass: P1 (minutes), P2 (hours) and P3 (date).
- Minute, hour, day, month and year form an existing calendar date and time.
- The transmitted weekday matches the transmitted date.

A single valid frame is not sufficient for clock synchronization, because parity bits do not
detect two bit errors within the same field. DCF77 time SHALL be considered **trusted** only after
the number of valid frames set by `required_consecutive_frames` (`[dcf77]`, default: 3) has been received in
consecutive minutes.

A valid frame SHALL be counted as consecutive to the previous valid frame when both conditions are met:

- Its decoded time is exactly one minute later than the decoded time of the previous frame, compared in
  UTC so that CET/CEST changes do not break the sequence.
- It is received 60 s (±5 s) after the previous frame, so that a lost frame restarts the sequence.

A valid frame that is not consecutive SHALL restart the count, and that frame SHALL count as the first
frame of the new sequence. Once the required number is reached, every further consecutive valid frame
SHALL also be trusted.

`dcf77-time-decoder.service` SHALL use only trusted DCF77 time to update the system clock, the
`~/clock/dcf77synchronized` file and the hardware RTC.

Frames SHALL be validated and counted continuously, including while NTP synchronization is available,
so that DCF77 can take over without delay when NTP becomes unavailable.

#### SW-TIME-006: DCF77 Frame Log

When `frame_log_enabled` (`[dcf77]`) is `yes`, `dcf77-time-decoder.service` SHALL append every valid
DCF77 frame (SW-TIME-005) as one line to a CSV file, for statistical analysis of DCF77 reception.

- The file name SHALL be derived from `frame_log_file` (`[dcf77]`, default
  `/home/admin/clock/dcf77_frames.csv`) by inserting the UTC month of reception, e.g.
  `dcf77_frames_2026-11.csv`, so that a new file is started every month.
- Each new file SHALL start with the header line
  `received_utc,decoded_local,timezone,consecutive_frames,trusted,ntp_available,clock_set,offset_s`:
  - `received_utc`: system time when the frame was decoded (ISO 8601, UTC, milliseconds)
  - `decoded_local`, `timezone`: time and CET/CEST flag transmitted by DCF77
  - `consecutive_frames`: position of the frame in the current consecutive sequence
  - `trusted`, `ntp_available`, `clock_set`: `yes`/`no` state at that moment
  - `offset_s`: DCF77 time minus system time, in seconds
- Each line SHALL be written to the file immediately after the frame is processed.
- Writing the log SHALL NOT affect time synchronization. A write failure SHALL be logged once as a
  WARNING and SHALL NOT stop the service.



### Development and Debugging Access

- SSH SHALL be enabled for development builds.
- The Pi SHALL connect to a configured 2.4 GHz Wi-Fi network.
- The device hostname SHALL be `pi2Wclock`.
- The device user SHALL be `admin`.
- The device password SHALL be `admin`.
- Remote access SHALL use password authenticated SSH.
- Application diagnostics SHALL be available via systemd journal.
- Application deployment SHALL support SSH-based transfer.
- Hardware debugging SHALL NOT require an OLED interface.
- Serial UART access MAY be enabled for boot troubleshooting.
- Production SSH and Wi-Fi policies SHALL be configurable.

### 3.3 Logging and Diagnostics

#### SW-LOG-001: Application Logging and Diagnostics

All application processes SHALL use `systemd-journald` for logging and diagnostics according to the following rules:

- **INFO** SHALL be used for significant normal operational events.
- **WARNING** SHALL be used for recoverable errors and abnormal operating conditions.
- **ERROR** SHALL be used for failed operations and serious errors.
- Error messages SHALL identify the affected component, operation, and cause of failure, when known.
- Routine periodic operations, such as normal display updates, SHALL NOT be logged.
- Logs SHALL be accessible and filterable by severity using `journalctl`.
- Application processes SHALL NOT create separate log files.
- Default logging threshold: INFO.
- Log storage and retention SHALL be the responsibility of operating system.
- Messages sent to `systemd-journald` SHALL include correct priorities.
- All application log messages SHALL be identifiable by their originating systemd service.
- Python script filenames SHALL NOT be used as the primary log identifiers.
- Significant application events SHALL use consistent, descriptive event identifiers to support filtering, diagnostics, 
  and event history analysis.
