#!/usr/bin/env python3
"""Simulation test for the DCF77 decoder in dcf77_time_decoder_service.py.

Builds DCF77 frames for known date/times, feeds them as simulated pulses
through the same pulse-processing code the service uses, and checks the
decoded result. No GPIO or root access is needed, so it runs on a PC too.

Usage (from the repository root or from ~/clock on the Pi):
    python3 test/dcf77_time_decoder_simulation.py
"""

import os
import sys
import tempfile
from datetime import datetime

# Make the service module importable from src/ (repository) or from
# the same directory (Pi, where both files are copied to ~/clock).
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
sys.path.insert(0, HERE)

import dcf77_time_decoder_service as dcf77  # noqa: E402


def set_bcd(bits, first, weights, value):
    """Write value into a BCD field starting at bit index `first`."""
    # Fill the largest weights first, e.g. 37 minutes = 20 + 10 + 4 + 2 + 1.
    for offset in reversed(range(len(weights))):
        if value >= weights[offset]:
            bits[first + offset] = 1
            value -= weights[offset]


def parity_bit(bits, first, last):
    """Return the even-parity bit for bits first..last."""
    return sum(bits[first:last + 1]) % 2


def build_frame(local_time, summer_time):
    """Build a valid 59-bit DCF77 frame for the given local time."""
    bits = [0] * dcf77.FRAME_LENGTH
    bits[20] = 1
    if summer_time:
        bits[17] = 1
    else:
        bits[18] = 1

    set_bcd(bits, 21, [1, 2, 4, 8, 10, 20, 40], local_time.minute)
    set_bcd(bits, 29, [1, 2, 4, 8, 10, 20], local_time.hour)
    set_bcd(bits, 36, [1, 2, 4, 8, 10, 20], local_time.day)
    set_bcd(bits, 42, [1, 2, 4], local_time.isoweekday())
    set_bcd(bits, 45, [1, 2, 4, 8, 10], local_time.month)
    set_bcd(bits, 50, [1, 2, 4, 8, 10, 20, 40, 80], local_time.year % 100)

    bits[28] = parity_bit(bits, 21, 27)
    bits[35] = parity_bit(bits, 29, 34)
    bits[58] = parity_bit(bits, 36, 57)
    return bits


def simulate(bits):
    """Feed one frame as pulses and return the decoded frames."""
    decoded = []

    def on_frame_decoded(local_time, timezone_name, decoded_at):
        decoded.append((local_time, timezone_name))

    decoder = dcf77.DCF77PulseDecoder(on_frame_decoded)

    # One pulse per second: 100 ms for bit 0, 200 ms for bit 1.
    now = 0.0
    for bit in bits:
        if bit == 0:
            pulse_seconds = 0.1
        else:
            pulse_seconds = 0.2
        decoder.pulse_started(now)
        decoder.pulse_ended(now + pulse_seconds)
        now += 1.0

    # Second 59 has no pulse; the second-0 pulse after the gap ends the frame.
    now += 1.0
    decoder.pulse_started(now)
    decoder.pulse_ended(now + 0.1)
    return decoded


def check(name, condition):
    print("%s  %s" % ("PASS" if condition else "FAIL", name))
    return condition


def feed_frames(frames, required_consecutive_frames=3):
    """Feed (minutes after start, seconds received) pairs to the checker.

    Returns the list of add_frame() results.
    """
    checker = dcf77.ConsecutiveFrameChecker(required_consecutive_frames)
    start = datetime(2026, 11, 23, 9, 41, tzinfo=dcf77.timezone.utc).timestamp()
    return [
        checker.add_frame(start + minute * 60, received_at)
        for minute, received_at in frames
    ]


def check_consecutive_frames():
    """Tests for ConsecutiveFrameChecker (SW-TIME-005)."""
    results = []

    results.append(check(
        "trusted only from the 3rd consecutive frame",
        feed_frames([(0, 0), (1, 60), (2, 120), (3, 180)])
        == [False, False, True, True],
    ))
    results.append(check(
        "required_consecutive_frames = 1 trusts the first frame",
        feed_frames([(0, 0)], required_consecutive_frames=1) == [True],
    ))
    results.append(check(
        "decoded time not +1 min restarts the count",
        feed_frames([(0, 0), (1, 60), (5, 120), (6, 180), (7, 240)])
        == [False, False, False, False, True],
    ))
    results.append(check(
        "missing minute restarts the count",
        # Minute 2 lost to noise: minute 3 arrives 120 s after minute 1.
        feed_frames([(0, 0), (1, 60), (3, 180), (4, 240), (5, 300)])
        == [False, False, False, False, True],
    ))
    results.append(check(
        "arrival within +/-5 s still counts",
        feed_frames([(0, 0), (1, 63), (2, 120)]) == [False, False, True],
    ))
    results.append(check(
        "broken sequence after trust is no longer trusted",
        feed_frames([(0, 0), (1, 60), (2, 120), (9, 180)])
        == [False, False, True, False],
    ))

    # CET -> CEST change: 01:59 CET is followed by 03:00 CEST (= +1 min UTC).
    checker = dcf77.ConsecutiveFrameChecker(2)
    checker.add_frame(
        dcf77.to_utc_timestamp(datetime(2026, 3, 29, 1, 59), "CET"), 0
    )
    results.append(check(
        "sequence continues across CET -> CEST change",
        checker.add_frame(
            dcf77.to_utc_timestamp(datetime(2026, 3, 29, 3, 0), "CEST"), 60
        ),
    ))
    return results


def check_frame_log():
    """Tests for the monthly CSV frame log (SW-TIME-006)."""
    results = []
    received_utc = datetime(
        2026, 11, 23, 19, 41, 0, 152000, tzinfo=dcf77.timezone.utc
    ).timestamp()

    results.append(check(
        "monthly file name",
        dcf77.monthly_log_path("/home/admin/clock/dcf77_frames.csv", received_utc)
        == "/home/admin/clock/dcf77_frames_2026-11.csv",
    ))

    line = dcf77.format_frame_log_line(
        received_utc, datetime(2026, 11, 23, 20, 41), "CET",
        3, True, True, False, -0.152,
    )
    results.append(check(
        "CSV line format",
        line == "2026-11-23T19:41:00.152Z,2026-11-23 20:41,CET,3,yes,yes,no,-0.152",
    ))

    # Header is written once, then one line per frame.
    with tempfile.TemporaryDirectory() as directory:
        frame_log = dcf77.FrameLog(os.path.join(directory, "dcf77_frames.csv"))
        frame_log.add(received_utc, line)
        frame_log.add(received_utc, line)
        path = os.path.join(directory, "dcf77_frames_2026-11.csv")
        with open(path) as log_file:
            lines = log_file.read().splitlines()
    results.append(check(
        "header written once, then frame lines",
        lines == [dcf77.FRAME_LOG_HEADER, line, line],
    ))

    # A write error must not stop the service.
    frame_log = dcf77.FrameLog("/nonexistent-directory/dcf77_frames.csv")
    frame_log.add(received_utc, line)
    results.append(check("write error is reported, not raised", frame_log.write_failed))
    return results


def main():
    results = []

    # Valid frames must decode to the encoded time and timezone.
    cases = [
        (datetime(2026, 11, 23, 9, 41), False, "CET"),
        (datetime(2026, 7, 4, 23, 59), True, "CEST"),
        (datetime(2028, 2, 29, 0, 0), False, "CET"),
    ]
    for local_time, summer_time, timezone_name in cases:
        decoded = simulate(build_frame(local_time, summer_time))
        results.append(check(
            "decode %s %s" % (local_time, timezone_name),
            decoded == [(local_time, timezone_name)],
        ))

    good_frame = build_frame(datetime(2026, 11, 23, 9, 41), False)

    # One flipped bit in each parity group must be rejected.
    for bit_index, field in [(23, "minute"), (31, "hour"), (47, "month")]:
        bad_frame = list(good_frame)
        bad_frame[bit_index] = 1 - bad_frame[bit_index]
        results.append(check(
            "reject flipped %s bit" % field, simulate(bad_frame) == []
        ))

    # Weekday that does not match the date must be rejected.
    # Swapping two weekday bits keeps the date parity valid.
    bad_frame = list(good_frame)
    bad_frame[42], bad_frame[43] = 0, 1   # Monday (1) -> Tuesday (2)
    results.append(check("reject wrong weekday", simulate(bad_frame) == []))

    # Missing pulse (58 bits) must be rejected.
    results.append(check("reject short frame", simulate(good_frame[:-1]) == []))

    # UTC conversion: 09:41 CET = 08:41 UTC, 12:00 CEST = 10:00 UTC.
    results.append(check(
        "CET to UTC",
        dcf77.to_utc_timestamp(datetime(2026, 11, 23, 9, 41), "CET")
        == datetime(2026, 11, 23, 8, 41, tzinfo=dcf77.timezone.utc).timestamp(),
    ))
    results.append(check(
        "CEST to UTC",
        dcf77.to_utc_timestamp(datetime(2026, 7, 4, 12, 0), "CEST")
        == datetime(2026, 7, 4, 10, 0, tzinfo=dcf77.timezone.utc).timestamp(),
    ))

    results.extend(check_consecutive_frames())
    results.extend(check_frame_log())

    failed = results.count(False)
    print("\n%d passed, %d failed" % (len(results) - failed, failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
