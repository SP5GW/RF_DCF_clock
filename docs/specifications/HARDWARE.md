# Hardware Specification

**Project:** Raspberry Pi Zero W Clock  
**Revision:** 0.3  
**Status:** Validated

## 1. Components

| Ref | Component                 | Model / description                      |
|-----|---------------------------|------------------------------------------|
| U1  | Main computer             | Raspberry Pi Zero W, PCB revision 1.1    |
| U2  | Real-time clock (RTC)     | DS3231SN RTC HAT with manually removed   |
|     |                           | SDA and SCL pull up '432' resistors      |
| U3  | Monochrome OLED           | DFRobot Fermion 0.96-inch OLED (DFR0650) |
|     |                           | SSD1306, 128 x 64                        |
| SW1 | Power button              | Normally-open momentary switch           |
| D1  | Wake-signal diode         | 1N4148                                   |
| D2  | Shutdown-signal diode     | 1N4148                                   |
| D3  | Activity status LED       | Green LED                                |
| D4  | Clock sync LED            | Tricolor LED                             |

The Raspberry Pi receives continuous regulated 5 V power. A Linux shutdown
halts the operating system but does **not** disconnect the 5 V supply.

## 2. GPIO and Supply Allocation

All GPIO numbers below use **BCM** numbering. Physical pins refer to the
Raspberry Pi 40-pin header. This table is the single source of truth for pin
assignments in this project.

| Physical pin | BCM GPIO | Signal              | Connections                    |
|--------------|----------|---------------------|--------------------------------|
| 1            | -        | 3V3                 | OLED; RTC                      |
| 3            | GPIO2    | I2C_SDA             | RTC, OLED                      |
| 5            | GPIO3    | I2C_SCL / WAKE      | RTC, OLED, D1 anode            |
| 6            | -        | GND                 | RTC, OLED, SW1 terminal 2      |
| 11           | GPIO17   | SHUTDOWN            | D2 anode                       |
| 13           | GPIO27   | ACT_LED             | R1 and D3 LED anode            |
| 15           | GPIO22   | DCF77_IN            | DCF77 digital output           |
| 35           | GPIO19   | CLK_SYNC_STAT_LED_R | D4 red anode and resistor R2   |
| 37           | GPIO26   | CLK_SYNC_STAT_LED_G | D4 green anode and resistor R3 |
| 39           | -        | GND                 | D4 cathode                     |

### Power-button wiring (SW1, D1 and D2)

Connect **WAKE (GPIO3, physical pin 5)** to the **anode of D1** and
**SHUTDOWN (GPIO17, physical pin 11)** to the **anode of D2**. Join the
**cathodes (striped ends)** of D1 and D2 together at `SW_NODE`, then connect
`SW_NODE` to **one terminal of SW1**. Connect **the other terminal of SW1**
to **GND (physical pin 6)**. SW1 is normally open: pressing it connects
`SW_NODE` to ground through the switch.

```text
WAKE / GPIO3 (pin 5) ------ D1 anode ->| cathode ---+
                                                    |
SHUTDOWN / GPIO17 (pin 11) - D2 anode ->| cathode ---+--- SW_NODE
                                                        |
                                               SW1 (normally open)
                                                        |
GND (pin 6) -------------------------------------------+
```

The diagram shows **connectivity**, not physical component positioning.
The diode cathode stripes face `SW_NODE`/SW1; they do **not** face the Pi.

Power to U1 is provided through an appropriate 5 V input. The RTC HAT 
header occupies additional physical pin 7/GPIO4 which is not connected.
Unlisted GPIOs are not assigned by this specification.

### Status LED

Connect **LED_ACT (GPIO27, physical pin 13)** to the **resistor R1** 
then connect other terminal of **resistor R1** to **anode of D3 LED**
and **cathode of D3 LED** to **GND (physical pin 6)**

```text
GPIO27 (pin 13) ── R1 330 Ω ── D3 LED anode (+)
                               D3 LED cathode (−) ── GND (pin 6)
```

### Clock Sync Status LED
Connect **CLK_SYNC_STAT_LED_R red anode** to the **resistor R2** and
then connect other terminal of **resistor R2** to **GPIO19 (physical pin 35)**

Connect **CLK_SYNC_STAT_LED_G green anode** to the **resistor R3** and
then connect other terminal of **resistor R3** to **GPIO26 (physical pin 37)**

Connect **CLK_SYNC_STAT_LED cathode** to the ground **GND (physical pin 39)**


```text
GPIO19 (pin 35) ── R2 330 Ω ── D4 LED red anode (+)
GPIO26 (pin 37) ── R3 330 Ω ── D4 LED green anode (+)
                               D4 LED cathode (−) ── GND (pin 39)
```

## 3. I2C Bus

| Property       | Value          |
|----------------|----------------|
| Interface      | I2C1           |
| Linux device   | `/dev/i2c-1`   |
| Logic level    | 3.3 V          |
| Initial speed  | 100 kHz        |

| Device            | 7-bit address |
|-------------------|---------------|
| DS3231SN RTC      | `0x68`        |
| DFRobot DFR0650   | `0x3C`        |

Both devices use the I2C signals assigned in Section 2.

## 4. RTC and OLED

**RTC (U2)**

- DS3231SN with a suitable backup battery; it retains time when main power
  is unavailable.
- `INT/SQW` and `32K` outputs are not used in this design.
- 4k8 '432' resistor are manually removed from the board: `docs/reference/DS3231_pullup_resistors_removed.png`. If not done
  RTC cannot work together with OLED due to too strong pull up.


**OLED (U3)**

- DFRobot DFR0650, 128 x 64 monochrome OLED with SSD1306 controller.
- Use its default I2C mode; SPI is not used.
- OLED module is powered by 3V3 voltage.
- Pins used exclusively for SPI mode are not connected.

## 5. Single-Button Shutdown and Wake Circuit

The circuit is wired as specified in Section 2, **Power-button wiring**.
Both diode cathodes join at the switch terminal; the other switch terminal
connects to ground. The diodes keep the WAKE and SHUTDOWN branches from
being directly connected to each other.

Expected behavior:

- **Running:** SW1 requests a graceful Linux shutdown through `SHUTDOWN`.
- **Halted with 5 V still applied:** SW1 is intended to wake U1 via `WAKE`.

## 6. Clock sync status LED

Clock sync three color status LED does not require any specific configuration and is 
controlled directly from application level.

## 6. Electrical Constraints

- Raspberry Pi GPIO uses 3.3 V logic; **never connect 5 V to a GPIO**.
- Use a common ground and disconnect external power before rewiring.
- Confirm RTC and OLED supply voltages and I2C pull-up voltages before power-on.
- The circuit provides safe *software shutdown only*; it does not switch off
  the Pi's power supply or provide deep sleep.

## 7. Hardware Acceptance Tests

Hardware acceptance tests completed by manual tester prior to software design:

| ID         | Test                              | Pass condition                             |
|------------|-----------------------------------|--------------------------------------------|
| HW_BASE-01 | Scan I2C bus                      | RTC `0xUU`, OLED `0x3C` detected           |
| HW_BASE-02 | Read RTC                          | Plausible time and date returned           |
| HW_BASE-03 | Press SW1 while running           | Graceful Linux shutdown begins             |
| HW_BASE-04 | Press SW1 after halt              | Pi boots successfully                      |
| HW_BASE-05 | Press SW1 during I2C traffic      | I2C communication recovers on release      |
| HW_BASE-06 | Hold SW1 during startup           | No persistent fault or unsafe behavior     |
| HW_BASE-07 | Repeat shutdown / wake 10 times   | All cycles complete successfully           |
| HW_BASE-08 | Start without network access      | Valid time restored from RTC               |
| HW_BASE-09 | Wake after shutdown or power on   | LED connected to GPIO27 behaves as ACT_LED | 
| HW_BASE-10 | Clock sync status                 | It is possible to set Clock sync status    |
|            |                                   | LED color to red, yellow and green         |

All manual tests have passed prior to the start of software development.

## 8. References

See `docs/reference`, locally stored manufacturer documents
for the Raspberry Pi Zero W, DS3231, and DFRobot DFR0650.