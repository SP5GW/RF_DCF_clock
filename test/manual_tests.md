
# led_clock_sync_status_service.py test


## Desired behaviour overview:

- GREEN: the NTP file was touched less than 2 hours ago.
- ORANGE: the DCF77 file was touched less than 10 hours ago, or the clock is still acquiring time. That means either less than 10 hours have passed since NTP stopped, or, if NTP hasn't synced since boot, the Pi has been up less than 30 minutes.
- RED: none of the above.
- Orange means both the red (GPIO19) and green (GPIO26) pins are on.

## Test specification

### Step 1

Disable wifi interface so ntp service will become unavailable after reboot
sudo nmcli connection modify LINGUAP connection.autoconnect no
sudo nmcli connection down LINGUAP

Pi is rebooted manually 

## Step 2

For first 30min status LED stays orange

After 30min status changes to red

## Step 3

enable wifi interface

sudo nmcli connection modify LINGUAP connection.autoconnect yes
sudo nmcli connection up LINGUAP
sudo systemctl restart systemd-timesyncd

timedatectl status
timedatectl timesync-status
stat /run/systemd/timesync/synchronized

LED turns green

## Step 4
sudo nmcli connection modify LINGUAP connection.autoconnect no
sudo nmcli connection down LINGUAP


after 2h led shall turn orange (19:40) (actual color change was observed at around 21:40)

# Step 5

enable wifi interface
sudo nmcli connection modify LINGUAP connection.autoconnect yes
sudo nmcli connection up LINGUAP
sudo systemctl restart systemd-timesyncd

ntp sync reestablished - led green

One improvement worth considering: Configure NetworkManager to restart systemd-timesyncd when Wi-Fi reconnects, if this problem occurs consistently.

To check wifi device status:
nmcli device status
nmcli -g GENERAL.STATE device show wlan0


admin@pi2Wclock:~/clock $ journalctl -u dcf77-time-decoder.service -n 50
Nov 23 21:17:24 pi2Wclock systemd[1]: Started dcf77-time-decoder.service - DCF77 Time Decoder.
Nov 23 21:17:37 pi2Wclock dcf77-time-decoder[474]: Started: config /home/admin/clock/clock.conf, GPIO22 active-high, ntp_sync_timeout=7200s, required_consecutive_frames=3, frame_log_enabled=yes
Nov 23 21:17:38 pi2Wclock dcf77-time-decoder[474]: NTP synchronization unavailable, DCF77 takes over
Nov 23 23:08:00 pi2Wclock dcf77-time-decoder[474]: DCF77: time trusted after 3 consecutive frames
Nov 23 23:08:01 pi2Wclock dcf77-time-decoder[474]: Clock: set from DCF77 to 2026-11-23 23:08 CET (correction +0.000 s)
Nov 23 23:18:00 pi2Wclock dcf77-time-decoder[474]: DCF77: frame sequence broken, waiting for 3 consecutive frames
Nov 24 01:12:00 pi2Wclock dcf77-time-decoder[474]: DCF77: time trusted after 3 consecutive frames
Nov 24 02:40:00 pi2Wclock dcf77-time-decoder[474]: DCF77: no valid frame received for 60 minutes
Nov 24 03:48:00 pi2Wclock dcf77-time-decoder[474]: DCF77: reception restored
Nov 24 03:48:00 pi2Wclock dcf77-time-decoder[474]: DCF77: frame sequence broken, waiting for 3 consecutive frames
Nov 24 04:46:00 pi2Wclock dcf77-time-decoder[474]: DCF77: time trusted after 3 consecutive frames
Nov 24 05:49:00 pi2Wclock dcf77-time-decoder[474]: DCF77: frame sequence broken, waiting for 3 consecutive frames
Nov 24 06:01:00 pi2Wclock dcf77-time-decoder[474]: DCF77: time trusted after 3 consecutive frames
Nov 24 06:11:59 pi2Wclock dcf77-time-decoder[474]: DCF77: frame sequence broken, waiting for 3 consecutive frames
Nov 24 06:23:00 pi2Wclock dcf77-time-decoder[474]: DCF77: time trusted after 3 consecutive frames
Nov 24 06:53:00 pi2Wclock dcf77-time-decoder[474]: DCF77: frame sequence broken, waiting for 3 consecutive frames
Nov 24 06:55:00 pi2Wclock dcf77-time-decoder[474]: DCF77: time trusted after 3 consecutive frames
Nov 24 07:01:00 pi2Wclock dcf77-time-decoder[474]: DCF77: frame sequence broken, waiting for 3 consecutive frames
Nov 24 07:02:59 pi2Wclock dcf77-time-decoder[474]: DCF77: time trusted after 3 consecutive frames
Nov 24 07:08:00 pi2Wclock dcf77-time-decoder[474]: DCF77: frame sequence broken, waiting for 3 consecutive frames
Nov 24 07:09:30 pi2Wclock dcf77-time-decoder[474]: NTP synchronization available, DCF77 not used





