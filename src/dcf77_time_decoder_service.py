#!/usr/bin/env python3
"""DCF77 time decoder service (SW-TIME-002).

Decodes the DCF77 radio time signal from the receiver GPIO and, while
NTP synchronization is unavailable, uses it to set the system clock.

How the DCF77 signal works:
- Every second the transmitter sends a pulse: ~100 ms means bit 0,
  ~200 ms means bit 1.
- In second 59 there is no pulse. This gap marks the end of the minute.
- One minute frame has 59 bits with minute, hour and date in BCD format,
  protected by three even-parity bits (P1, P2, P3).
- The decoded frame describes the minute that starts at the next
  second-0 pulse, i.e. right when the gap ends.

What the service does (no direct communication with other processes,
SW-GENERAL-004):
- NTP is considered unavailable when ntp_sync_file is missing or older
  than ntp_sync_timeout.
- DCF77 time is trusted only after required_consecutive_frames valid
  frames were received in consecutive minutes, each exactly one minute
  later than the previous one (SW-TIME-005).
- While NTP is unavailable, every trusted DCF77 frame:
    1. sets the system clock,
    2. touches dcf77_sync_file (read by the LED service),
    3. writes the system time to the hardware RTC (SW-TIME-004).
- While NTP is available, frames are still decoded but the clock is left
  to NTP.
- When frame_log_enabled is yes, every valid frame is appended to a monthly
  CSV file for statistics (SW-TIME-006).

All settings are read from the shared configuration file
/home/admin/clock/clock.conf (SW-GENERAL-005).

Usage:
    dcf77_time_decoder_service.py                  run the service
    dcf77_time_decoder_service.py --verbose        also log every received bit
    dcf77_time_decoder_service.py --config <file>  use another config file

The service must run as root: setting the clock needs CAP_SYS_TIME and
/dev/rtc0 is accessible only by root.
"""

import argparse
import configparser
import logging
import os
import queue
import signal
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone


CONFIG_FILE = "/home/admin/clock/clock.conf"

# Exit code for configuration errors. The unit file uses
# RestartPreventExitStatus=2 so systemd does not restart in a loop.
EXIT_CONFIG_ERROR = 2

# Pulse classification.
ZERO_THRESHOLD_MS = 150   # shorter pulse = bit 0, longer pulse = bit 1
MIN_PULSE_MS = 50         # shorter pulses are treated as noise
MARKER_GAP_SECONDS = 1.5  # longer gap between pulses = minute marker

FRAME_LENGTH = 59

# Two frames are consecutive when the second one arrives 60 s (+/- this
# tolerance) after the first one.
FRAME_INTERVAL_TOLERANCE_SECONDS = 5

# Warn when no valid frame was received for this long.
NO_RECEPTION_WARNING_SECONDS = 3600

# Priority numbers understood by systemd-journald when they are
# written as a "<N>" prefix at the start of a line on stderr.
JOURNAL_PRIORITIES = {
    logging.DEBUG: 7,
    logging.INFO: 6,
    logging.WARNING: 4,
    logging.ERROR: 3,
    logging.CRITICAL: 2,
}


# ---------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------

class JournalFormatter(logging.Formatter):
    """Prefix each message with its journald priority, e.g. "<4>"."""

    def format(self, record):
        priority = JOURNAL_PRIORITIES.get(record.levelno, 6)
        return "<%d>%s" % (priority, record.getMessage())


def setup_logging(verbose):
    """Log to journald when run by systemd, else to the terminal."""
    handler = logging.StreamHandler(sys.stderr)

    # systemd sets JOURNAL_STREAM when stderr is connected to the journal.
    if "JOURNAL_STREAM" in os.environ:
        handler.setFormatter(JournalFormatter())
    else:
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(message)s")
        )

    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(level=level, handlers=[handler])


# ---------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------

def read_positive_int(config, section, key):
    """Read a required whole number greater than zero."""
    text = config.get(section, key)
    try:
        value = int(text, 0)   # base 0 also accepts hex such as 0x3C
    except ValueError:
        value = 0
    if value <= 0:
        raise ValueError(
            "[%s] %s must be a whole number greater than 0, got %r"
            % (section, key, text)
        )
    return value


def load_config(path):
    """Read the settings this service needs from the shared config file.

    Raises ValueError with a readable message when the file cannot be
    read or a setting is missing or invalid.
    """
    config = configparser.ConfigParser()
    if not config.read(path):
        raise ValueError("cannot read configuration file %s" % path)

    try:
        return {
            "ntp_sync_timeout": read_positive_int(config, "ntp", "ntp_sync_timeout"),
            "ntp_sync_file": config.get("ntp", "ntp_sync_file"),
            "gpio_pin": read_positive_int(config, "dcf77", "gpio_pin"),
            "active_high": config.getboolean("dcf77", "active_high"),
            "required_consecutive_frames": read_positive_int(
                config, "dcf77", "required_consecutive_frames"
            ),
            "dcf77_sync_file": config.get("dcf77", "dcf77_sync_file"),
            "frame_log_enabled": config.getboolean("dcf77", "frame_log_enabled"),
            "frame_log_file": config.get("dcf77", "frame_log_file"),
        }
    except (configparser.Error, ValueError) as error:
        raise ValueError("%s: %s" % (path, error))


# ---------------------------------------------------------------------
# DCF77 frame decoding
# ---------------------------------------------------------------------

def bit_name(index):
    """Return the DCF77 field name for a 0-based bit index (--verbose)."""
    if index <= 14:
        return "reserved/weather"
    if index == 15:
        return "call bit"
    if index == 16:
        return "time shift announcement"
    if index in (17, 18):
        return "timezone (CEST/CET)"
    if index == 19:
        return "leap second announcement"
    if index == 20:
        return "time info start"
    if index <= 27:
        return "minutes"
    if index == 28:
        return "parity P1 (minutes)"
    if index <= 34:
        return "hours"
    if index == 35:
        return "parity P2 (hours)"
    if index <= 41:
        return "day of month"
    if index <= 44:
        return "weekday"
    if index <= 49:
        return "month"
    if index <= 57:
        return "year"
    if index == 58:
        return "parity P3 (date)"
    return "unknown"


def bcd_value(bits, first, weights):
    """Decode a BCD field that starts at bit index `first`.

    Each bit has a weight, e.g. minutes use 1, 2, 4, 8, 10, 20, 40.
    """
    value = 0
    for offset, weight in enumerate(weights):
        value += bits[first + offset] * weight
    return value


def has_even_parity(bits, first, last):
    """Check even parity of bits first..last (the last one is the parity bit).

    Even parity means the number of 1 bits, including the parity bit,
    is even.
    """
    ones = sum(bits[first:last + 1])
    return ones % 2 == 0


def decode_frame(bits):
    """Decode a 59-bit frame.

    Returns (local_time, timezone_name) or None when the frame is invalid.
    local_time is a datetime without timezone information.
    """
    if len(bits) != FRAME_LENGTH:
        return None

    # Bit 20 always marks the start of the time information.
    if bits[20] != 1:
        return None

    # Parity groups: minutes 21..28, hours 29..35, date 36..58.
    if not has_even_parity(bits, 21, 28):
        return None
    if not has_even_parity(bits, 29, 35):
        return None
    if not has_even_parity(bits, 36, 58):
        return None

    minute = bcd_value(bits, 21, [1, 2, 4, 8, 10, 20, 40])
    hour = bcd_value(bits, 29, [1, 2, 4, 8, 10, 20])
    day = bcd_value(bits, 36, [1, 2, 4, 8, 10, 20])
    weekday = bcd_value(bits, 42, [1, 2, 4])          # 1 = Monday
    month = bcd_value(bits, 45, [1, 2, 4, 8, 10])
    year = 2000 + bcd_value(bits, 50, [1, 2, 4, 8, 10, 20, 40, 80])

    try:
        local_time = datetime(year, month, day, hour, minute)
    except ValueError:
        # For example month 13 or 31 February.
        return None

    # The transmitted weekday must match the transmitted date.
    if weekday != local_time.isoweekday():
        return None

    # Bit 17 set = summer time (CEST), bit 18 set = standard time (CET).
    if bits[17] == 1 and bits[18] == 0:
        timezone_name = "CEST"
    else:
        timezone_name = "CET"

    return local_time, timezone_name


def to_utc_timestamp(local_time, timezone_name):
    """Convert DCF77 local time to seconds since epoch (UTC)."""
    # CET is UTC+1, CEST is UTC+2.
    if timezone_name == "CEST":
        utc_offset = timedelta(hours=2)
    else:
        utc_offset = timedelta(hours=1)

    return local_time.replace(tzinfo=timezone(utc_offset)).timestamp()


class ConsecutiveFrameChecker:
    """Decides when DCF77 time can be trusted (SW-TIME-005).

    A single frame is protected only by parity bits, which do not detect
    two bit errors in the same field. Requiring several frames received in
    consecutive minutes, each exactly one minute later than the previous
    one, makes a wrong time very unlikely.
    """

    def __init__(self, required_consecutive_frames):
        self.required_consecutive_frames = required_consecutive_frames
        self.consecutive_frames = 0
        self.last_utc_time = None
        self.last_received_at = None

    def add_frame(self, utc_time, received_at):
        """Register a valid frame. Return True if its time can be trusted.

        utc_time     decoded time, seconds since epoch (UTC)
        received_at  time.monotonic() value when the frame was decoded
        """
        if self.follows_last_frame(utc_time, received_at):
            self.consecutive_frames += 1
        else:
            # Start a new sequence with this frame as the first one.
            self.consecutive_frames = 1

        self.last_utc_time = utc_time
        self.last_received_at = received_at

        return self.consecutive_frames >= self.required_consecutive_frames

    def follows_last_frame(self, utc_time, received_at):
        """True if this frame comes exactly one minute after the last one."""
        if self.last_utc_time is None:
            return False

        # The decoded time must be exactly one minute later. Comparing UTC
        # times keeps the sequence valid across CET/CEST changes.
        if utc_time - self.last_utc_time != 60:
            return False

        # The frame must also arrive about one minute later, so a missing
        # minute (e.g. one frame lost to noise) restarts the sequence.
        interval = received_at - self.last_received_at
        return abs(interval - 60) <= FRAME_INTERVAL_TOLERANCE_SECONDS


# ---------------------------------------------------------------------
# DCF77 pulse processing
# ---------------------------------------------------------------------

class DCF77PulseDecoder:
    """Turns pulse lengths into bits and bits into decoded frames.

    It has no GPIO code, so it can also be fed with simulated pulses
    (see test/dcf77_time_decoder_simulation.py).

    on_frame_decoded(local_time, timezone_name, decoded_at) is called for
    every valid frame. decoded_at is a time.monotonic() value.
    """

    def __init__(self, on_frame_decoded):
        self.on_frame_decoded = on_frame_decoded
        self.bits = []
        self.pulse_start = None
        self.last_pulse_end = None

    def pulse_started(self, now):
        """Called when the receiver output becomes active."""
        self.pulse_start = now

    def pulse_ended(self, now):
        """Called when the receiver output becomes inactive."""
        if self.pulse_start is None:
            return

        pulse_ms = (now - self.pulse_start) * 1000
        self.pulse_start = None
        self.process_pulse(pulse_ms, now)

    def process_pulse(self, pulse_ms, now):
        """Handle one finished pulse of length pulse_ms."""
        # A long gap since the previous pulse is the minute marker:
        # the previous frame is complete.
        if self.last_pulse_end is not None:
            gap = now - self.last_pulse_end
            if gap > MARKER_GAP_SECONDS:
                self.finish_frame(now)

        self.last_pulse_end = now

        if pulse_ms < MIN_PULSE_MS:
            logging.debug("Noise pulse ignored: %.1f ms", pulse_ms)
            return

        if pulse_ms < ZERO_THRESHOLD_MS:
            bit = 0
        else:
            bit = 1

        self.bits.append(bit)
        index = len(self.bits) - 1
        logging.debug(
            "Bit %02d [%-24s] : %d (%.1f ms)",
            index, bit_name(index), bit, pulse_ms,
        )

    def finish_frame(self, now):
        """Decode the collected bits, report the result and start over."""
        frame_length = len(self.bits)
        result = decode_frame(self.bits)
        self.bits = []

        if result is None:
            logging.debug(
                "DCF77: frame with %d bits discarded (incomplete or invalid)",
                frame_length,
            )
            return

        local_time, timezone_name = result
        logging.debug(
            "DCF77: decoded %s %s",
            local_time.strftime("%Y-%m-%d %H:%M"), timezone_name,
        )
        self.on_frame_decoded(local_time, timezone_name, now)


def open_receiver_input(pulse_decoder, gpio_pin, active_high):
    """Connect the DCF77 receiver GPIO to the pulse decoder."""
    # Imported here so the decoding code can be tested on a PC
    # without gpiozero installed.
    from gpiozero import DigitalInputDevice

    # pull_up=True: the input is "active" when LOW (active-low receiver).
    # pull_up=False: pull-down, the input is "active" when HIGH.
    receiver_input = DigitalInputDevice(gpio_pin, pull_up=not active_high)

    # gpiozero calls these from its own background thread.
    receiver_input.when_activated = (
        lambda: pulse_decoder.pulse_started(time.monotonic())
    )
    receiver_input.when_deactivated = (
        lambda: pulse_decoder.pulse_ended(time.monotonic())
    )
    return receiver_input


# ---------------------------------------------------------------------
# Frame log for statistics (SW-TIME-006)
# ---------------------------------------------------------------------

FRAME_LOG_HEADER = (
    "received_utc,decoded_local,timezone,consecutive_frames,"
    "trusted,ntp_available,clock_set,offset_s"
)


def monthly_log_path(base_path, received_utc):
    """Insert the month into the file name.

    /home/admin/clock/dcf77_frames.csv -> .../dcf77_frames_2026-11.csv
    """
    root, extension = os.path.splitext(base_path)
    month = datetime.fromtimestamp(received_utc, timezone.utc).strftime("%Y-%m")
    return "%s_%s%s" % (root, month, extension)


def yes_no(value):
    return "yes" if value else "no"


def format_frame_log_line(received_utc, local_time, timezone_name,
                          consecutive_frames, trusted, ntp_available,
                          clock_set, offset):
    """Return one CSV line (without newline) for the frame log."""
    received = datetime.fromtimestamp(received_utc, timezone.utc)
    # Milliseconds are enough: e.g. 2026-11-23T19:41:00.152Z
    received_text = received.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"

    return "%s,%s,%s,%d,%s,%s,%s,%.3f" % (
        received_text,
        local_time.strftime("%Y-%m-%d %H:%M"),
        timezone_name,
        consecutive_frames,
        yes_no(trusted),
        yes_no(ntp_available),
        yes_no(clock_set),
        offset,
    )


def append_line(path, line):
    """Append one line; write the CSV header first if the file is new.

    The file is opened and closed for every line, so nothing is lost
    when the power fails.
    """
    is_new_file = not os.path.exists(path)
    with open(path, "a") as log_file:
        if is_new_file:
            log_file.write(FRAME_LOG_HEADER + "\n")
        log_file.write(line + "\n")


class FrameLog:
    """Writes valid frames to the monthly CSV file.

    A write error is reported once as a WARNING; the service keeps running.
    """

    def __init__(self, base_path):
        self.base_path = base_path
        self.write_failed = False

    def add(self, received_utc, line):
        path = monthly_log_path(self.base_path, received_utc)
        try:
            append_line(path, line)
        except OSError as error:
            if not self.write_failed:
                logging.warning("Frame log: cannot write %s: %s", path, error)
                self.write_failed = True
            return

        if self.write_failed:
            logging.info("Frame log: writing to %s works again", path)
            self.write_failed = False


# ---------------------------------------------------------------------
# NTP status and clock updates
# ---------------------------------------------------------------------

def is_ntp_available(settings):
    """True if NTP synchronized within ntp_sync_timeout."""
    try:
        last_sync = os.stat(settings["ntp_sync_file"]).st_mtime
    except FileNotFoundError:
        return False

    return time.time() - last_sync < settings["ntp_sync_timeout"]


def set_system_clock(new_time):
    """Set the system clock (seconds since epoch). Needs CAP_SYS_TIME."""
    time.clock_settime(time.CLOCK_REALTIME, new_time)


def write_rtc():
    """Copy the system time to the hardware RTC (SW-TIME-004)."""
    subprocess.run(
        ["hwclock", "--systohc", "--utc"],
        check=True,
        capture_output=True,
        text=True,
        timeout=15,
    )


def touch_file(path):
    """Create the file if needed and set its mtime to now."""
    with open(path, "a"):
        pass
    os.utime(path, None)


def update_clock_from_dcf77(frame, settings, is_first_update):
    """Set the system clock and RTC from a trusted frame.

    Returns True when the system clock was updated.
    """
    local_time, timezone_name, decoded_at = frame

    # The frame was decoded at decoded_at; add the time that has passed
    # since then (normally only milliseconds).
    new_time = (
        to_utc_timestamp(local_time, timezone_name)
        + (time.monotonic() - decoded_at)
    )
    correction = new_time - time.time()

    try:
        set_system_clock(new_time)
    except OSError as error:
        logging.error("Clock: cannot set system clock: %s", error)
        return False

    # Tell the LED service that DCF77 synchronization happened.
    try:
        touch_file(settings["dcf77_sync_file"])
    except OSError as error:
        logging.error(
            "Clock: cannot update %s: %s", settings["dcf77_sync_file"], error
        )

    try:
        write_rtc()
    except (OSError, subprocess.SubprocessError) as error:
        logging.error("RTC: cannot write system time to RTC: %s", error)

    if is_first_update:
        level = logging.INFO
    else:
        level = logging.DEBUG
    logging.log(
        level,
        "Clock: set from DCF77 to %s %s (correction %+.3f s)",
        local_time.strftime("%Y-%m-%d %H:%M"), timezone_name, correction,
    )
    return True


# ---------------------------------------------------------------------
# Main program
# ---------------------------------------------------------------------

stop_requested = False


def request_stop(signum, frame):
    """Stop gracefully on systemd's SIGTERM or Ctrl+C."""
    global stop_requested
    stop_requested = True


def parse_arguments():
    parser = argparse.ArgumentParser(
        description="Decode DCF77 and set the clock when NTP is unavailable."
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="log every received bit and frame (debug level)",
    )
    parser.add_argument(
        "--config",
        default=CONFIG_FILE,
        help="configuration file (default: %s)" % CONFIG_FILE,
    )
    return parser.parse_args()


def run_service(settings, decoded_frames):
    """Main loop: watch NTP status and apply decoded DCF77 frames."""
    ntp_was_available = None
    dcf77_is_active = False
    frame_checker = ConsecutiveFrameChecker(
        settings["required_consecutive_frames"]
    )
    dcf77_was_trusted = False
    last_frame_time = time.monotonic()
    reception_warning_given = False
    frame_log = FrameLog(settings["frame_log_file"])

    while not stop_requested:
        # Wait up to 1 second for a decoded frame from the GPIO thread.
        try:
            frame = decoded_frames.get(timeout=1)
        except queue.Empty:
            frame = None

        ntp_available = is_ntp_available(settings)

        if ntp_available != ntp_was_available:
            if ntp_available:
                logging.info("NTP synchronization available, DCF77 not used")
            else:
                logging.warning(
                    "NTP synchronization unavailable, DCF77 takes over"
                )
            ntp_was_available = ntp_available
            dcf77_is_active = False

        if frame is not None:
            last_frame_time = time.monotonic()
            if reception_warning_given:
                logging.info("DCF77: reception restored")
                reception_warning_given = False

            # Frames are checked also while NTP works, so DCF77 can take
            # over immediately when NTP becomes unavailable.
            local_time, timezone_name, decoded_at = frame
            dcf77_utc = to_utc_timestamp(local_time, timezone_name)
            # System time at the moment the frame was decoded, taken
            # before the clock may be changed below.
            received_utc = time.time() - (time.monotonic() - decoded_at)

            trusted = frame_checker.add_frame(dcf77_utc, decoded_at)
            logging.debug(
                "DCF77: %d consecutive frame(s), %d required",
                frame_checker.consecutive_frames,
                settings["required_consecutive_frames"],
            )

            newly_trusted = trusted and not dcf77_was_trusted
            if newly_trusted:
                logging.info(
                    "DCF77: time trusted after %d consecutive frames",
                    frame_checker.consecutive_frames,
                )
            elif dcf77_was_trusted and not trusted:
                logging.info(
                    "DCF77: frame sequence broken, waiting for %d "
                    "consecutive frames",
                    settings["required_consecutive_frames"],
                )
            dcf77_was_trusted = trusted

            clock_set = False
            if trusted and not ntp_available:
                # Log the clock update as INFO when DCF77 takes over from
                # NTP and when time is trusted again after a broken
                # sequence; the updates in between are logged as DEBUG.
                clock_set = update_clock_from_dcf77(
                    frame, settings,
                    is_first_update=newly_trusted or not dcf77_is_active,
                )
                if clock_set:
                    dcf77_is_active = True

            if settings["frame_log_enabled"]:
                line = format_frame_log_line(
                    received_utc, local_time, timezone_name,
                    frame_checker.consecutive_frames, trusted,
                    ntp_available, clock_set,
                    offset=dcf77_utc - received_utc,
                )
                frame_log.add(received_utc, line)

        no_frame_seconds = time.monotonic() - last_frame_time
        if (no_frame_seconds > NO_RECEPTION_WARNING_SECONDS
                and not reception_warning_given):
            logging.warning(
                "DCF77: no valid frame received for %d minutes",
                no_frame_seconds / 60,
            )
            reception_warning_given = True


def main():
    args = parse_arguments()
    setup_logging(args.verbose)

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)

    try:
        settings = load_config(args.config)
    except ValueError as error:
        logging.error("Config: %s", error)
        return EXIT_CONFIG_ERROR

    # Frames are decoded in gpiozero's thread and handed over to the main
    # thread through this queue, so slow work (setting the RTC) never
    # delays the measurement of the next pulse.
    decoded_frames = queue.Queue()

    def on_frame_decoded(local_time, timezone_name, decoded_at):
        decoded_frames.put((local_time, timezone_name, decoded_at))

    pulse_decoder = DCF77PulseDecoder(on_frame_decoded)

    try:
        receiver_input = open_receiver_input(
            pulse_decoder, settings["gpio_pin"], settings["active_high"]
        )
    except Exception as error:
        logging.error(
            "DCF77: cannot open GPIO%d: %s", settings["gpio_pin"], error
        )
        return 1

    if settings["active_high"]:
        polarity = "active-high"
    else:
        polarity = "active-low"
    logging.info(
        "Started: config %s, GPIO%d %s, ntp_sync_timeout=%ds, "
        "required_consecutive_frames=%d, frame_log_enabled=%s",
        args.config, settings["gpio_pin"], polarity,
        settings["ntp_sync_timeout"],
        settings["required_consecutive_frames"],
        yes_no(settings["frame_log_enabled"]),
    )

    try:
        run_service(settings, decoded_frames)
    finally:
        receiver_input.close()
        logging.info("Stopped")

    return 0


if __name__ == "__main__":
    sys.exit(main())
