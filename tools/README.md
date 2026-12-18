# Tools

## legate-check.py

Read-only check of everything Legate needs: device model, the `hid-lenovo-go` kernel driver, the controller's configuration interface, `acpi_call`, the charge limit interface, and tools that would conflict. It explains how to fix anything missing and exits with status 1 if a requirement is missing. No writes and no ACPI calls.

```bash
python3 tools/legate-check.py
```

`--details` also lists the interface behind each feature (power light variant, fan RPM and temperature sources, platform-profile owner, loaded modules), which is useful in bug reports. Each GitHub release attaches the script, so users can run it without cloning the repository (see the [README](../README.md#check-your-system)).

## Controller diagnostic

`py_modules/legion_usb.py` doubles as a command-line diagnostic for the controller's configuration protocol, used to establish the results in [docs/hardware-record.md](../docs/hardware-record.md). Run it on the handheld with games, Decky's Legate panel and other controller tools closed:

```bash
sudo python3 py_modules/legion_usb.py --help
```

Options that claim the controller's vendor interface briefly rebind the driver, which can reset the controller's OS mode.

| Option | Effect |
|---|---|
| none, `--buttons`, `--raw-buttons`, `--watch-mode` | Interface inventory, sampled physical buttons, raw HID comparison, or a 90 s watch of the OS mode. No writes. |
| `--probe`, `--probe --all`, `--probe --rb`, `--check-y1` | GETs over Direct USB. |
| `--compare-windows`, `--restore-linux` | Switch the controller OS mode to compare button output; the second returns to Linux. No mapping writes. |
| `--test-rear` | Assigns each rear button to A in turn, checks the physical output and restores each row. Asks for confirmation. |
| `--test-rear-multi` | Assigns Y1 → A, Y2 → B, Y3 → X, M2 → Y, M3 → LB together, checks each, then restores all rows. Asks for confirmation. |
| `--check-rear BACKUP` | GET-only comparison against the backup JSON a test run wrote. |
| `--restore-rear BACKUP` | Recovery for an interrupted test run on the same device. Use only the command that run printed; it refuses unrelated changes. |
| `--clear-y1` | Targeted recovery for a Y1 → A assignment on the original test firmware. |

Test runs save a private JSON backup of all 30 mapping rows and the starting OS mode under `/var/tmp`. A backup records one run; never apply it to a later configuration.
