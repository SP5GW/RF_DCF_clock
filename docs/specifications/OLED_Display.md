# OLED Display Specification

**Project:** Raspberry Pi Zero W Clock  
**Revision:** 0.3  
**Status:** Validated

## Scope and authority
This document defines the clock's OLED layout. It is the source of truth for the OLED display layout. 
Hardware wiring belongs in HARDWARE.md; application architecture, deployment, diplay behaviour and system 
services belong in SOFTWARE.md.

## Display hardware
- Display hardware is specified in `docs/specifications/HARDWARE.md`

## Layout
- Layout reference is stored at `docs/specifications/images/oled-layout.png`.

## Implementation boundaries
- Do not add status icons, power-button handling, extra screens, or alternate layouts.

## Acceptance criteria
OLED display tests, which be completed by manual tester:

| ID           | Test                       | Passcondition                                           |
|--------------|----------------------------|---------------------------------------------------------|
| OLED_BASE-01 | Time row                   | Large HH:MM and smaller SS on one horizontally centered | 
|              |                            | row without clipping at any time of day                 |
| OLED_BASE-02 | Minutes-to-seconds spacing | Exactly 1 pixel of nominal advance; no textual space is |
|              |                            | inserted                                                |
| OLED_BASE-03 | Blinking colon             | Blinks once per second, vertically centered against     |
|              |                            | the large digits, with no horizontal movement           |
| OLED_BASE-04 | Divider                    | 1-pixel divider appears equally spaced between time     | 
|              |                            | and date lines                                          |
| OLED_BASE-05 | Date                       | Appears below the divider, centered, in the format Tue  | 
|              |                            | 10 Nov                                                  |