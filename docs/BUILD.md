# Raspberry Pi Zero W Clock — Software Image Build

## 1. Base image and Raspberry Pi Imager

- Target: Raspberry Pi Zero W v1.1, Raspberry Pi OS Lite **32-bit**.
- Image preparation tool: Raspberry Pi Imager **v2.0.12**.
- Hostname: `pi2Wclock`.
- Time zone: `Europe/Warsaw`; city: Warsaw, Poland.
- Keyboard layout: `pl`.
- User: `admin`; the source specifies password `admin`. Select stronger password in production system.
- Wi-Fi: configured in Imager (network name and password are recorded as `xxx` in the source).
- SSH: enabled with password authentication.
- Enable USB Gadget Mode following the Raspberry Pi instructions recorded in the source:
  https://www.raspberrypi.com/news/usb-gadget-mode-in-raspberry-pi-os-ssh-over-usb/?utm_source=chatgpt.com
  also available at: `docs/reference/rbpi_usbgadget_mode.pdf`

 **Do not to modify `cmdline.txt` and `config.txt` manually for USB Gadget Mode as was done historically**. Use instead Imager application as specified above.

After writing the image, insert the prepared microSD card and power on the Pi. The source warns that first boot may take more than 10 minutes.

## 2. First access and connectivity checks

### USB Gadget connection

On Windows, inspect the USB Ethernet adapter with:

```powershell
ipconfig /all
```

```powershell
Ethernet adapter Ethernet 3:

   Connection-specific DNS Suffix  . :
   Description . . . . . . . . . . . : Raspberry Pi USB Remote NDIS Network Device #2
   Physical Address. . . . . . . . . : 4E-0C-A1-93-2E-EF
   DHCP Enabled. . . . . . . . . . . : Yes
   Autoconfiguration Enabled . . . . : Yes
   Link-local IPv6 Address . . . . . : fe80::75df:4c9e:20ec:685a%52(Preferred)
   IPv4 Address. . . . . . . . . . . : 10.12.194.12(Preferred)
   Subnet Mask . . . . . . . . . . . : 255.255.255.240
   Lease Obtained. . . . . . . . . . : niedziela, 8 listopada 2026 09:30:52
   Lease Expires . . . . . . . . . . : niedziela, 8 listopada 2026 10:30:53
   Default Gateway . . . . . . . . . : 10.12.194.1
   DHCP Server . . . . . . . . . . . : 10.12.194.1
   DHCPv6 IAID . . . . . . . . . . . : 877530273
   DHCPv6 Client DUID. . . . . . . . : 00-01-00-01-2B-E4-FD-09-4C-52-62-19-15-EE
   DNS Servers . . . . . . . . . . . : 10.12.194.1
   NetBIOS over Tcpip. . . . . . . . : Enabled
```

Access Pi from Windows through USB Gadget networking using below default IP address:

```powershell
ping pi2Wclock.local
ssh admin@10.12.194.1
```

### Wi-Fi connection

To access Pi through WiFi, following commands can be used:

```bash
nmap -sn 192.168.1.0/24
ping pi2Wclock.home
```

In above nmap command example use IP address and mask of your network instead of `192.168.1.0/24`. 
You can find it using below command:

```powershell
ipconfig /all
```

### General troubleshooting and verification

Useful access and restart commands to be used during troubleshooting:

```bash
sudo shutdown -h now
sudo reboot
ssh-keygen -R 10.12.194.1
```

Run `ssh-keygen -R` on the SSH client if a stale host-key entry is preventing reconnection, after verifying the host identity.

Boot-time troubleshooting commands:

```bash
systemd-analyze time
systemd-analyze blame | head -15
systemctl --failed
```

### USB Gadget troubleshooting and verification

Commands recorded in `SOFTWARE.md`:

```bash
sudo rpi-usb-gadget status
ip link show usb0
nmcli device status
ls /sys/class/udc
lsmod | grep -E 'dwc2|g_ether|libcomposite'
sudo dmesg | grep -iE 'dwc2|g_ether|gadget|udc'
grep -nE '^\[|dwc2|otg_mode' /boot/firmware/config.txt
sudo dmesg | grep -iE 'dwc2|udc|gadget|usb' | tail -60
```

Copy ssh ssh key to pi directory so there will be no need to login every time you access pi from this coputer:

```powershell
type $env:USERPROFILE\.ssh\id_rsa.pub | ssh admin@10.12.194.1 "mkdir -p ~/.ssh && chmod 700 ~/.ssh && cat >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys"
```

## 3. Configure I²C and the RTC

### Enable I²C

Run:

```bash
sudo raspi-config
```

Select **Interface Options → I2C → Yes**. The source states that this enables `dtparam=i2c_arm=on` in `/boot/firmware/config.txt`, or changes an existing disabled setting to `on`. **Do not add a duplicate entry.**

### RTC and shutdown overlays

Edit `/boot/firmware/config.txt`. 

```bash
sudo nano /boot/firmware/config.txt
```

with directives in the common `[all]` section, alongside existing settings:

```ini
[all]
# Enabled by raspi-config (do not duplicate an existing setting)
dtparam=i2c_arm=on

# Added manually: DS3231 RTC
dtoverlay=i2c-rtc,ds3231

# Added manually: GPIO17 shutdown button
dtoverlay=gpio-shutdown,gpio_pin=17,active_low=1,gpio_pull=up
```

Preserve unrelated existing settings. GPIO3 hardware wake-up requires **no additional overlay**, and the source says not to assign `gpio-shutdown` to GPIO3 because it is also I²C SCL. Reboot after these changes:

```bash
sudo reboot
```

### RTC and I²C utilities

Start with installation of required i2c utilities:

```bash
sudo apt update
sudo apt install -y i2c-tools
sudo apt install -y util-linux-extra
```

### Verify changes after reboot

Verify changes after reboot with the following commands:

After installation of the tools run simple tests, to verify if i2c devices 
(oled display and rtc) are detected:

```bash
sudo i2cdetect -y 1
     0  1  2  3  4  5  6  7  8  9  a  b  c  d  e  f
00:                         -- -- -- -- -- -- -- --
10: -- -- -- -- -- -- -- -- -- -- -- -- -- -- -- --
20: -- -- -- -- -- -- -- -- -- -- -- -- -- -- -- --
30: -- -- -- -- -- -- -- -- -- -- -- -- 3c -- -- --
40: -- -- -- -- -- -- -- -- -- -- -- -- -- -- -- --
50: -- -- -- -- -- -- -- -- -- -- -- -- -- -- -- --
60: -- -- -- -- -- -- -- -- UU -- -- -- -- -- -- --
70: -- -- -- -- -- -- -- --
```

UU will be relplaced with 68 if rtc driver has not yet claimed the device. 
This would mean that command.txt file has not been updated with rtc dtoverlay.

3c is the address of OLED display.


Verify that ds-1307 driver is active

```bash
cat /sys/class/rtc/rtc0/name
rtc-ds1307 1-0068
```

Read the time stored in RTC
```bash
sudo hwclock --show
dmesg | grep -Ei 'rtc|ds3231|ds1307'
timedatectl status
```


## 3. Install OLED application dependencies

System packages and development utilities from the source:

```bash
sudo apt update
sudo apt install -y python3 python3-venv python3-pip \
    python3-dev python3-pil python3-smbus \
    i2c-tools
```

Create a virtual environment:

```bash
mkdir -p ~/clock
cd ~/clock
python3 -m venv --system-site-packages .venv
```

Install the OLED library with prerequisities:

```bash
sudo apt update
sudo apt install -y python3-cbor2
~/clock/.venv/bin/python -m pip install luma.oled
```

Install the font package:

```bash
sudo apt install -y fonts-dejavu-core
```

You can use the following test program to verfiy OLED display operation: `clock_oled_display_service_test.py`. 

## Install the shared configuration file (clock.conf)

All application services read their settings from one shared file,
`/home/admin/clock/clock.conf` (SW-GENERAL-005). Install it before any of the
services. Every setting is required: if the file or a setting is missing or
invalid, the service logs an ERROR naming the setting and does not start.

From the Windows PowerShell in the local repository:

```powershell
scp C:\Users\Admin\Documents\RF_DCF_Clock\deploy\config\clock.conf admin@10.12.194.1:/home/admin/clock/
```

> Copying the file again from the repository overwrites settings changed on the Pi.

### Changing settings

Edit the file on the Pi, then restart the services that use the changed
section (see the comments in the file):

```bash
nano ~/clock/clock.conf
sudo systemctl restart led-clock-sync-status dcf77-time-decoder oled-clock-display
journalctl -u led-clock-sync-status -u dcf77-time-decoder -u oled-clock-display -n 20
```

Each service logs `Started: config /home/admin/clock/clock.conf, ...` with the
values it uses, or `Config: ...` with the reason it did not start.

### Testing with other settings

Every service accepts `--config <file>`, so you can test different settings
without changing the installed file:

```bash
cp ~/clock/clock.conf /tmp/test.conf
nano /tmp/test.conf
~/clock/.venv/bin/python ~/clock/led_clock_sync_status_service.py --config /tmp/test.conf
```

### DCF77 frame log (statistics)

With `frame_log_enabled = yes` in `[dcf77]`, the DCF77 decoder appends every
valid frame to a monthly CSV file (SW-TIME-006), e.g.
`/home/admin/clock/dcf77_frames_2026-11.csv`. Show the latest frames:

```bash
tail -n 5 ~/clock/dcf77_frames_$(date -u +%Y-%m).csv
```

DCF77 sends at most one frame per minute, so the number of lines in one hour
divided by 60 is the reception success rate for that hour. The files are not
deleted automatically (about 3.5 MB per month); copy them to the PC for
analysis, e.g.:

```powershell
scp "admin@10.12.194.1:/home/admin/clock/dcf77_frames_*.csv" C:\Users\Admin\Documents\
```

## 4. Configure and verify the oled-clock-display service


Copy  clock_oled_display_service.py to Pi from your local repository:

```bash
scp ~/Documents/RF_DCF_Clock/src/clock_oled_display_service.py admin@10.12.194.1:/home/admin/clock
scp ~/Documents/RF_DCF_Clock/deploy/systemd/oled-clock-display.service admin@10.12.194.1:/etc/systemd/system/
```

and 

```bash
scp C:\Users\Admin\Documents\RF_DCF_Clock\deploy\systemd\oled-clock-display.service admin@10.12.194.1:/home/admin/
```

from Pi cli:

```bash
sudo mv /home/admin/oled-clock-display.service /etc/systemd/system/
```

Start/enable and check status of the service:

```bash
sudo systemctl start oled-clock-display
sudo systemctl status oled-clock-display.service
sudo systemctl enable --now oled-clock-display.service
```


## 5. Move the ACT LED to GPIO27

Manually edit config.txt configuration file:

```bash
sudo nano /boot/firmware/config.txt
```

Add under `[all]`:

```ini
dtparam=act_led_gpio=27
dtparam=act_led_activelow=off
```

Reboot Pi for changes to take effect.


## 6. Install and activate the led-clock-sync-status service

The service shows the clock synchronization status on the tricolor D4 LED
(SW-TIME-003): GREEN = NTP, ORANGE = DCF77 fallback / acquiring time,
RED = no synchronization. It turns the LED off when it stops.

### 6.1 Prerequisites

Make sure Wi-Fi auto-connect is enabled again if it was disabled for testing:

```bash
sudo nmcli connection modify LINGUAP connection.autoconnect yes
sudo nmcli connection up LINGUAP
```

Install the GPIO library (the virtual environment uses system site packages):

```bash
sudo apt update
sudo apt install -y python3-gpiozero python3-lgpio
~/clock/.venv/bin/python -c "import gpiozero, lgpio; print('GPIO libraries OK')"
```

Use the apt packages rather than `pip install`: they are the versions the
service was tested with, and they are kept up to date by Raspberry Pi OS updates.

Make sure the shared configuration file is installed (see *Install the shared
configuration file*):

```bash
ls -l ~/clock/clock.conf
```

Check that NTP synchronization is running and that `admin` is in the `gpio` group:

```bash
systemctl is-active systemd-timesyncd     # expected: active
groups admin                              # must include: gpio
```

### 6.2 Copy files to the Pi

From the Windows PowerShell in the local repository:

```powershell
scp C:\Users\Admin\Documents\RF_DCF_Clock\src\led_clock_sync_status_service.py admin@10.12.194.1:/home/admin/clock/
scp C:\Users\Admin\Documents\RF_DCF_Clock\deploy\systemd\led-clock-sync-status.service admin@10.12.194.1:/home/admin/
```

### 6.3 Test manually before installing

Stop it with Ctrl+C after each step:

```bash
cd ~/clock
.venv/bin/python led_clock_sync_status_service.py --test-leds   # red, orange, green, off
.venv/bin/python led_clock_sync_status_service.py               # expected: GREEN
```

### 6.4 Install the unit file

From Pi cli (`install` sets root ownership and correct permissions):

```bash
sudo install -m 644 -o root -g root ~/led-clock-sync-status.service /etc/systemd/system/
rm ~/led-clock-sync-status.service
sudo systemd-analyze verify /etc/systemd/system/led-clock-sync-status.service
sudo systemctl daemon-reload
```

`systemd-analyze verify` prints nothing when the unit file is correct.

### 6.5 Start and check the service

```bash
sudo systemctl start led-clock-sync-status
sudo systemctl status led-clock-sync-status
journalctl -u led-clock-sync-status -n 20
```

Expected:

- Status shows `active (running)`.
- The journal contains `Started: config /home/admin/clock/clock.conf, ntp_sync_timeout=7200s ...`
  and `Clock sync status: GREEN (...)`.
- D4 LED is green.

Check that log priorities reach the journal (should list nothing during normal operation):

```bash
journalctl -u led-clock-sync-status -p warning
```

### 6.6 Enable at boot and verify after reboot

```bash
sudo systemctl enable led-clock-sync-status
sudo reboot
```

After reboot:

```bash
systemctl is-enabled led-clock-sync-status    # expected: enabled
systemctl is-active led-clock-sync-status     # expected: active
journalctl -u led-clock-sync-status -b
```

Expected: D4 LED is orange right after boot (no NTP sync yet) and turns
green once `systemd-timesyncd` synchronizes.

Check the service restarts after a crash (`Restart=on-failure`):

```bash
sudo systemctl kill -s KILL led-clock-sync-status
sleep 5
systemctl is-active led-clock-sync-status     # expected: active
```

### 6.7 Changing settings

The service uses the `[ntp]` and `[sync_status_led]` sections and
`dcf77_sync_file` from `[dcf77]` in `~/clock/clock.conf`. Edit the file, then restart:

```bash
nano ~/clock/clock.conf
sudo systemctl restart led-clock-sync-status
journalctl -u led-clock-sync-status -n 5
```

To try the LED states with short timeouts, use a test copy of the file
(see *Testing with other settings*), e.g. `ntp_sync_timeout = 60` and
`dcf77_sync_timeout = 120`.

### 6.8 Updating the script

Copy the new `led_clock_sync_status_service.py` as in 6.2, then:

```bash
sudo systemctl restart led-clock-sync-status
journalctl -u led-clock-sync-status -n 20
```

### 6.9 Rollback

```bash
sudo systemctl disable --now led-clock-sync-status
sudo rm /etc/systemd/system/led-clock-sync-status.service
sudo systemctl daemon-reload
```

### 6.10 Manual LED check without the service

Commands to check LED operation directly (service must be stopped):

Turn the LED red:

```bash
sudo pinctrl set 19 op dh
```

Turn the LED yellow

```bash
sudo pinctrl set 26 op dh
```

Turn the LED green

```bash
sudo pinctrl set 19 op dl
```

Turn off LED

```bash
sudo pinctrl set 26 op dl
```
## 7. Install the SSH login banner

At every SSH login the Pi shows a short summary of the clock application:
its purpose, the meaning of both LEDs, the state of the application services,
NTP synchronization status and where the application files are located.

The banner is generated by the script `deploy/motd/20-clock-status`.
`pam_motd` runs all executable scripts in `/etc/update-motd.d/` at login in
alphabetical order, so the `20-` prefix places the clock summary right after
the kernel line (`10-uname`) and before the USB Gadget hint
(`99-rpi-usb-gadget`).

> The file name must contain only letters, digits, `-` and `_`.
> `run-parts` silently skips files with a dot in the name (e.g. `.sh`).

### 7.1 Copy the script to the Pi

From the Windows PowerShell in the local repository:

```powershell
scp C:\Users\Admin\Documents\RF_DCF_Clock\deploy\motd\20-clock-status admin@10.12.194.1:/home/admin/
```

### 7.2 Install the script

```bash
sudo install -m 755 ~/20-clock-status /etc/update-motd.d/20-clock-status
rm ~/20-clock-status
```

The script must be executable (`755`) and owned by root, otherwise it is not run at login.

### 7.3 Preview the banner

```bash
run-parts /etc/update-motd.d/
```
or re-ssh to pi!

The colored clock summary should appear after the `Linux pi2Wclock ...` line.

### 7.4 clockstatus Command Alias

Add the following systemclock command alias to .bash_aliases file which is invoked by ~/.bashrc
nano ~/.bash_aliases

# System commands
alias clockstatus='/etc/update-motd.d/20-clock-status'

Then reload bashrc:

source ~/.bashrc

And test that command works:

clockstatus

### 7.5 Updating the banner

Repeat steps 7.1 to 7.3. `install` replaces the existing file in `/etc/update-motd.d/`.

## 8. WiFi Status Change and Check

### Show WiFi Device Status

nmcli device status
nmcli -g GENERAL.STATE device show wlan0

### Activate WiFi

sudo nmcli connection modify LINGUAP connection.autoconnect yes
sudo nmcli connection up LINGUAP

sometime restart of systemd-timesyncd is required to restore ntp sync over wifi
sudo systemctl restart systemd-timesyncd

### Deactivate WiFi

sudo nmcli connection modify LINGUAP connection.autoconnect no
sudo nmcli connection down LINGUAP

## 9. Log browsing

journalctl -u dcf77-time-decoder.service
journalctl -u time-sync-status.service
journalctl -u oled-display.service

### Display latest 50 entries

journalctl -u dcf77-time-decoder.service -n 50

### Monitor Logs in Real Time

journalctl -u dcf77-time-decoder.service -f