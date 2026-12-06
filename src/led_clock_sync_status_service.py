#!/usr/bin/env python3
"""Clock sync status LED service (SW-TIME-003).

Shows the system clock synchronization status on the tricolor D4 LED:

    GREEN  - NTP synchronization happened within ntp_sync_timeout.
    ORANGE - NTP is unavailable, but DCF77 fallback is active
             or synchronization is still being acquired.
    RED    - no valid time synchronization.

The service never talks to other processes directly (SW-GENERAL-004).
It only reads the modification time (mtime) of two files:

    ntp_sync_file    touched by systemd-timesyncd after each NTP sync
    dcf77_sync_file  touched by dcf77-time-decoder after each DCF77 sync

All settings are read from the shared configuration file
/home/admin/clock/clock.conf (SW-GENERAL-005).

Usage:

    led_clock_sync_status_service.py                    run the service
    led_clock_sync_status_service.py --test-leds        show each color, then exit
    led_clock_sync_status_service.py --config <file>    use another config file
"""

import argparse
import configparser
import logging
import os
import signal
import sys
import time

from gpiozero import LED


CONFIG_FILE = "/home/admin/clock/clock.conf"

# Exit code for configuration errors. The unit file uses
# RestartPreventExitStatus=2 so systemd does not restart in a loop.
EXIT_CONFIG_ERROR = 2

GREEN = "GREEN"
ORANGE = "ORANGE"
RED = "RED"
OFF = "OFF"

# Seconds each color is shown by --test-leds.
TEST_STEP_SECONDS = 3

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


def setup_logging():
    """Log to journald when run by systemd, else to the terminal."""
    handler = logging.StreamHandler(sys.stderr)

    # systemd sets JOURNAL_STREAM when stderr is connected to the journal.
    if "JOURNAL_STREAM" in os.environ:
        handler.setFormatter(JournalFormatter())
    else:
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(message)s")
        )

    logging.basicConfig(level=logging.INFO, handlers=[handler])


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
            "dcf77_sync_file": config.get("dcf77", "dcf77_sync_file"),
            "red_gpio_pin": read_positive_int(config, "sync_status_led", "red_gpio_pin"),
            "green_gpio_pin": read_positive_int(config, "sync_status_led", "green_gpio_pin"),
            "dcf77_sync_timeout": read_positive_int(config, "sync_status_led", "dcf77_sync_timeout"),
            "ntp_sync_boot": read_positive_int(config, "sync_status_led", "ntp_sync_boot"),
            "check_interval": read_positive_int(config, "sync_status_led", "check_interval"),
        }
    except (configparser.Error, ValueError) as error:
        raise ValueError("%s: %s" % (path, error))


# ---------------------------------------------------------------------
# Reading synchronization status
# ---------------------------------------------------------------------

def read_mtime(path):
    """Return the file's modification time, or None if it is missing."""
    try:
        return os.stat(path).st_mtime
    except FileNotFoundError:
        return None
    except OSError as error:
        logging.warning("Status: cannot read %s: %s", path, error)
        return None


def read_uptime():
    """Return seconds since boot.

    /proc/uptime is not affected when NTP or DCF77 changes the system
    clock, so it is a reliable way to measure time since startup.
    """
    with open("/proc/uptime") as uptime_file:
        return float(uptime_file.read().split()[0])


def decide_color(now, uptime, ntp_mtime, dcf77_mtime, settings):
    """Choose the LED color according to SW-TIME-003.

    now          current system time (seconds since epoch)
    uptime       seconds since boot
    ntp_mtime    mtime of the NTP file, or None if it does not exist
    dcf77_mtime  mtime of the DCF77 file, or None if it does not exist
    """
    ntp_timeout = settings["ntp_sync_timeout"]
    dcf77_timeout = settings["dcf77_sync_timeout"]

    # 1. GREEN: recent NTP synchronization has the highest priority.
    if ntp_mtime is not None and now - ntp_mtime < ntp_timeout:
        return GREEN

    # From here on NTP is unavailable.

    # 2. ORANGE: a recent DCF77 synchronization.
    if dcf77_mtime is not None and now - dcf77_mtime < dcf77_timeout:
        return ORANGE

    # 3. ORANGE: still inside the grace period for acquiring time.
    #    The NTP file lives in /run, which is emptied at every boot,
    #    so a missing file means "no NTP sync since startup".
    if ntp_mtime is None:
        if uptime < settings["ntp_sync_boot"]:
            return ORANGE
    else:
        # NTP was declared unavailable when its timeout expired.
        ntp_lost_at = ntp_mtime + ntp_timeout
        if now - ntp_lost_at < dcf77_timeout:
            return ORANGE

    # 4. RED: none of the conditions above is satisfied.
    return RED


def describe_age(now, mtime):
    """Return a short human readable age, e.g. "12 min ago"."""
    if mtime is None:
        return "never"
    minutes = int((now - mtime) / 60)
    return "%d min ago" % minutes


def check_status(settings):
    """Read the status files and return (color, description)."""
    now = time.time()
    uptime = read_uptime()
    ntp_mtime = read_mtime(settings["ntp_sync_file"])
    dcf77_mtime = read_mtime(settings["dcf77_sync_file"])

    color = decide_color(now, uptime, ntp_mtime, dcf77_mtime, settings)

    description = "NTP sync %s, DCF77 sync %s, uptime %d min" % (
        describe_age(now, ntp_mtime),
        describe_age(now, dcf77_mtime),
        int(uptime / 60),
    )
    return color, description


# ---------------------------------------------------------------------
# LED output
# ---------------------------------------------------------------------

class StatusLed:
    """Drives the real tricolor LED through gpiozero.

    Orange is shown by switching on both the red and the green part.
    """

    def __init__(self, red_pin, green_pin):
        self.red = LED(red_pin)
        self.green = LED(green_pin)

    def show(self, color):
        """Switch the LED to GREEN, ORANGE, RED or OFF."""
        if color in (RED, ORANGE):
            self.red.on()
        else:
            self.red.off()

        if color in (GREEN, ORANGE):
            self.green.on()
        else:
            self.green.off()

    def close(self):
        """Turn the LED off and release the GPIO pins."""
        self.show(OFF)
        self.red.close()
        self.green.close()


# ---------------------------------------------------------------------
# Main program
# ---------------------------------------------------------------------

stop_requested = False


def request_stop(signum, frame):
    """Stop gracefully on systemd's SIGTERM or Ctrl+C."""
    global stop_requested
    stop_requested = True


def wait(seconds):
    """Sleep in small steps so a stop request is handled quickly."""
    end_time = time.monotonic() + seconds
    while not stop_requested and time.monotonic() < end_time:
        time.sleep(0.2)


def run_led_test(led):
    """Show every color for a few seconds, then exit."""
    for color in (RED, ORANGE, GREEN, OFF):
        if stop_requested:
            break
        logging.info("LED test: %s", color)
        led.show(color)
        wait(TEST_STEP_SECONDS)


def run_service(led, settings):
    """Check the status periodically and update the LED on changes."""
    last_color = None

    while not stop_requested:
        color, description = check_status(settings)

        if color != last_color:
            logging.info(
                "Clock sync status: %s (%s)", color, description
            )
            led.show(color)
            last_color = color

        wait(settings["check_interval"])


def parse_arguments():
    parser = argparse.ArgumentParser(
        description="Show clock synchronization status on the D4 LED."
    )
    parser.add_argument(
        "--test-leds",
        action="store_true",
        help="show red, orange, green and off, then exit",
    )
    parser.add_argument(
        "--config",
        default=CONFIG_FILE,
        help="configuration file (default: %s)" % CONFIG_FILE,
    )
    return parser.parse_args()


def main():
    args = parse_arguments()
    setup_logging()

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)

    try:
        settings = load_config(args.config)
    except ValueError as error:
        logging.error("Config: %s", error)
        return EXIT_CONFIG_ERROR

    try:
        led = StatusLed(settings["red_gpio_pin"], settings["green_gpio_pin"])
    except Exception as error:
        logging.error(
            "LED: cannot open GPIO%d/GPIO%d: %s",
            settings["red_gpio_pin"], settings["green_gpio_pin"], error,
        )
        return 1

    logging.info(
        "Started: config %s, ntp_sync_timeout=%ds dcf77_sync_timeout=%ds "
        "ntp_sync_boot=%ds",
        args.config,
        settings["ntp_sync_timeout"],
        settings["dcf77_sync_timeout"],
        settings["ntp_sync_boot"],
    )

    try:
        if args.test_leds:
            run_led_test(led)
        else:
            run_service(led, settings)
    finally:
        led.close()
        logging.info("Stopped")

    return 0


if __name__ == "__main__":
    sys.exit(main())
