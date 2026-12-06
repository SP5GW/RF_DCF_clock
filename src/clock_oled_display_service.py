
#!/usr/bin/env python3

import argparse
import configparser
import logging
import os
import select
import signal
import sys
import termios
import time
import tty
from datetime import datetime

from PIL import Image, ImageDraw, ImageFont
from luma.core.interface.serial import i2c
from luma.oled.device import ssd1306


# Shared configuration file (SW-GENERAL-005).
CONFIG_FILE = "/home/admin/clock/clock.conf"

# Exit code for configuration errors. The unit file uses
# RestartPreventExitStatus=2 so systemd does not restart in a loop.
EXIT_CONFIG_ERROR = 2

# OLED hardware
WIDTH = 128
HEIGHT = 64

# Display layout
FONT_PATH = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
SECONDS_SIZE = 14
TIME_GAP = 1
TIME_Y = 2
DIVIDER_Y = 38
DATE_Y = 47


def setup_logging():
    """Log to journald when run by systemd, else to the terminal."""
    handler = logging.StreamHandler(sys.stderr)

    # systemd sets JOURNAL_STREAM when stderr is connected to the journal.
    # The "<3>" style prefix sets the journald priority (3 = error).
    if "JOURNAL_STREAM" in os.environ:
        handler.setFormatter(JournalFormatter())
    else:
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(message)s")
        )

    logging.basicConfig(level=logging.INFO, handlers=[handler])


class JournalFormatter(logging.Formatter):
    """Prefix each message with its journald priority, e.g. "<4>"."""

    PRIORITIES = {
        logging.DEBUG: 7,
        logging.INFO: 6,
        logging.WARNING: 4,
        logging.ERROR: 3,
        logging.CRITICAL: 2,
    }

    def format(self, record):
        priority = self.PRIORITIES.get(record.levelno, 6)
        return "<%d>%s" % (priority, record.getMessage())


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
            "i2c_port": read_positive_int(config, "oled_display", "i2c_port"),
            "i2c_address": read_positive_int(config, "oled_display", "i2c_address"),
        }
    except (configparser.Error, ValueError) as error:
        raise ValueError("%s: %s" % (path, error))


def parse_arguments():
    parser = argparse.ArgumentParser(
        description="Show the system clock on the OLED display."
    )
    parser.add_argument(
        "--config",
        default=CONFIG_FILE,
        help="configuration file (default: %s)" % CONFIG_FILE,
    )
    return parser.parse_args()


def text_width(draw, text, font):
    return draw.textlength(text, font=font)


def text_height(draw, text, font):
    bbox = draw.textbbox(
        (0, 0), text, font=font, anchor="lt"
    )
    return bbox[3] - bbox[1]


def load_fonts():
    measure = ImageDraw.Draw(
        Image.new("1", (WIDTH, HEIGHT))
    )

    seconds_font = ImageFont.truetype(
        FONT_PATH, SECONDS_SIZE
    )

    # Largest time font that fits horizontally and
    # above the divider.
    big_font = None

    for size in range(36, 15, -1):
        candidate = ImageFont.truetype(FONT_PATH, size)

        total_width = (
            text_width(measure, "88:88", candidate)
            + TIME_GAP
            + text_width(measure, "88", seconds_font)
        )

        digit_height = text_height(
            measure, "88", candidate
        )

        if (
            total_width <= WIDTH - 2
            and TIME_Y + digit_height < DIVIDER_Y
        ):
            big_font = candidate
            break

    if big_font is None:
        raise RuntimeError("Clock font does not fit")

    # Largest date font that fits the date area.
    date_font = None

    for size in range(18, 10, -1):
        candidate = ImageFont.truetype(FONT_PATH, size)

        if (
            text_width(
                measure, "Wed 30 Sep", candidate
            ) <= WIDTH - 4
            and DATE_Y + text_height(
                measure, "Wed 30 Sep", candidate
            ) <= HEIGHT - 1
        ):
            date_font = candidate
            break

    if date_font is None:
        raise RuntimeError("Date font does not fit")

    return big_font, seconds_font, date_font


def render_clock(display, fonts, now):
    big_font, seconds_font, date_font = fonts

    image = Image.new("1", (WIDTH, HEIGHT), 0)
    draw = ImageDraw.Draw(image)

    hours = now.strftime("%H")
    minutes = now.strftime("%M")
    seconds = now.strftime("%S")
    date_text = now.strftime("%a %d %b")

    hours_w = text_width(draw, hours, big_font)
    colon_w = text_width(draw, ":", big_font)
    minutes_w = text_width(draw, minutes, big_font)
    seconds_w = text_width(
        draw, seconds, seconds_font
    )

    # Center the entire HH:MMSS group.
    total_width = (
        hours_w
        + colon_w
        + minutes_w
        + TIME_GAP
        + seconds_w
    )
    x = (WIDTH - total_width) / 2

    # Hours
    draw.text(
        (x, TIME_Y),
        hours,
        font=big_font,
        fill=255,
        anchor="lt",
    )
    x += hours_w

    # Vertically center the blinking colon
    # relative to the large digits.
    digit_h = text_height(draw, "88", big_font)
    colon_h = text_height(draw, ":", big_font)

    colon_y = TIME_Y + (digit_h - colon_h) / 2

    if now.second % 2 == 0:
        draw.text(
            (x, colon_y),
            ":",
            font=big_font,
            fill=255,
            anchor="lt",
        )

    # Always reserve colon width to prevent shifting.
    x += colon_w

    # Minutes
    draw.text(
        (x, TIME_Y),
        minutes,
        font=big_font,
        fill=255,
        anchor="lt",
    )
    x += minutes_w + TIME_GAP

    # Smaller seconds aligned with bottom of digits.
    seconds_h = text_height(
        draw, "88", seconds_font
    )
    seconds_y = TIME_Y + digit_h - seconds_h

    draw.text(
        (x, seconds_y),
        seconds,
        font=seconds_font,
        fill=255,
        anchor="lt",
    )

    # Divider at Y = 38
    draw.line(
        (2, DIVIDER_Y, WIDTH - 3, DIVIDER_Y),
        fill=255,
    )

    # Centered date
    date_w = text_width(
        draw, date_text, date_font
    )
    date_x = (WIDTH - date_w) / 2

    draw.text(
        (date_x, DATE_Y),
        date_text,
        font=date_font,
        fill=255,
        anchor="lt",
    )

    # Transfer frame to OLED.
    display.display(image)


stop_requested = False


def request_stop(signum, frame):
    """Stop gracefully on systemd's SIGTERM."""
    global stop_requested
    stop_requested = True


def main():
    args = parse_arguments()
    setup_logging()

    try:
        settings = load_config(args.config)
    except ValueError as error:
        logging.error("Config: %s", error)
        return EXIT_CONFIG_ERROR

    signal.signal(signal.SIGTERM, request_stop)
    serial = i2c(
        port=settings["i2c_port"],
        address=settings["i2c_address"],
    )

    display = ssd1306(
        serial,
        width=WIDTH,
        height=HEIGHT,
    )

    fonts = load_fonts()

    fd = sys.stdin.fileno()
    old_settings = None

    if sys.stdin.isatty():
        old_settings = termios.tcgetattr(fd)
        tty.setcbreak(fd)

    last_tick = None

    try:
        while not stop_requested:
            now = datetime.now()
            tick = now.replace(microsecond=0)

            if tick != last_tick:
                render_clock(display, fonts, now)
                last_tick = tick

            # Detect Ctrl+X without blocking the clock.
            if old_settings is not None:
                ready, _, _ = select.select(
                    [sys.stdin], [], [], 0.05
                )

                if ready:
                    key = sys.stdin.buffer.read(1)

                    if key == b"\x18":
                        break
            else:
                time.sleep(0.05)

    except KeyboardInterrupt:
        pass

    finally:
        if old_settings is not None:
            termios.tcsetattr(
                fd,
                termios.TCSADRAIN,
                old_settings,
            )

        display.clear()

    return 0


if __name__ == "__main__":
    sys.exit(main())
