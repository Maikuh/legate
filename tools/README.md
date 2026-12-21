# Tools

## legate-check.py

Read-only check of everything Legate needs: device model, the `hid-lenovo-go` kernel driver, the controller's configuration interface, `acpi_call`, the charge limit interface, and tools that would conflict. It explains how to fix anything missing and exits with status 1 if a requirement is missing. No writes and no ACPI calls.

```bash
python3 tools/legate-check.py
```

`--details` also lists the interface behind each feature (power light variant, fan RPM and temperature sources, platform-profile owner, loaded modules), which is useful in bug reports. Each GitHub release attaches the script, so users can run it without cloning the repository (see the [README](../README.md#check-your-system)).

## legate-wake-log.py

Log for rare problems after a reboot or wake: controllers that stay off until the halves are detached and reattached, or stick rings that stay dark while input works. It sends nothing to the controller. It records changes in USB presence, driver binding and the vendor hidraw node, whether `04 3c` reports flow (stopping after 3 s of silence, as Legion Space's sleep watchdog does), changes in report bytes 4/7/8 (where Legion Space reads each half's link state), the rings' cached brightness and colour (`brightness`, `multi_intensity`; reading them sends nothing), gamepad evdev activity, InputPlumber, and matching kernel messages. Each resume or device change adds 90 s of per-second counts. No key codes or keyboard input are logged. The service also runs it with `--lighting`, which reads the rings' `enabled`, `effect`, `mode`, `profile` and `speed` 10 s after start and after each resume. The driver answers those by sending read-only GETs to the controller, the same ones Legate makes, so that is the one part that is not passive. It also logs the controller's replies to lighting commands (`SET_RGB`, `GET_RGB`, `SET_FEATURE`) from any program, since replies reach every hidraw reader. A `GET_RGB` profile reply carries effect, red, green, blue, brightness and speed, and refreshes the driver's cached values. A `SET_RGB` reply followed by a cached change means a write through the driver's sysfs files; a `SET_RGB` reply with no cached change means a program wrote hidraw directly, bypassing the driver. The log stays under about 4 MB (`/var/log/legate-wake.log` plus one rotated file).

Install once and leave it running until the problem happens:

```bash
sudo install -m 755 tools/legate-wake-log.py /usr/local/bin/
sudo install -m 644 tools/legate-wake-log.service /etc/systemd/system/
sudo systemctl enable --now legate-wake-log
```

When the pads are dead, mark the moment, press a few buttons, then mark again after you reattach the halves:

```bash
sudo legate-wake-log.py --mark "pads dead"
sudo legate-wake-log.py --mark "reattached"
```

Remove it with `sudo systemctl disable --now legate-wake-log` and delete the two installed files.

## legate-diagnostic.py

`tools/legate-diagnostic.py` is a command-line diagnostic for the controller's configuration protocol, used to establish the results in [docs/hardware-record.md](../docs/hardware-record.md). Run it from a clone of this repository on the handheld, with games, Decky's Legate panel and other controller tools closed:

```bash
sudo python3 tools/legate-diagnostic.py --help
```

Options that claim the controller's vendor interface briefly rebind the driver, which can reset the controller's OS mode.

| Option                                                   | Effect                                                                                                                        |
| -------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------- |
| none, `--buttons`, `--raw-buttons`, `--watch-mode`       | Interface inventory, sampled physical buttons, raw HID comparison, or a 90 s watch of the OS mode. No writes.                 |
| `--probe`, `--probe --all`, `--probe --rb`, `--check-y1` | GETs over Direct USB.                                                                                                         |
| `--compare-windows`, `--restore-linux`                   | Switch the controller OS mode to compare button output; the second returns to Linux. No mapping writes.                       |
| `--test-rear`                                            | Assigns each rear button to A in turn, checks the physical output and restores each row. Asks for confirmation.               |
| `--test-rear-multi`                                      | Assigns Y1 → A, Y2 → B, Y3 → X, M2 → Y, M3 → LB together, checks each, then restores all rows. Asks for confirmation.         |
| `--check-rear BACKUP`                                    | GET-only comparison against the backup JSON a test run wrote.                                                                 |
| `--restore-rear BACKUP`                                  | Recovery for an interrupted test run on the same device. Use only the command that run printed; it refuses unrelated changes. |
| `--clear-y1`                                             | Targeted recovery for a Y1 → A assignment on the original test firmware.                                                      |

Test runs save a private JSON backup of all 30 mapping rows and the starting OS mode under `/var/tmp`. A backup records one run; never apply it to a later configuration.

Each back-button change in the Legate panel saves the same kind of file as `/var/tmp/legion-rear-edit-*.json`, and only the last five are kept. If a change was interrupted, `--check-rear` compares the controller with the newest one and `--restore-rear` undoes that single change.
