# Security policy

Legate's backend runs as root and writes to the controller, ACPI methods and sysfs, so a bug in input handling or file access can matter beyond the plugin.

## Supported versions

Only the latest release gets fixes.

## Reporting a vulnerability

Report privately through [GitHub's private vulnerability reporting](https://github.com/Maikuh/legate/security/advisories/new). Do not open a public issue.

Include the Legate version, what an attacker needs (local user, another Decky plugin, physical access), and steps or a proof of concept. Once a fix is released, the advisory is published with credit unless you prefer otherwise.

## Out of scope

- Legate running as root at all: Decky requires the `root` flag for the controller, `/proc/acpi/call` and sysfs writes. The README says so before install.
- Problems in Decky Loader, the kernel driver or `acpi_call` themselves; report those upstream.
- Hardware damage from settings the firmware accepts, such as an aggressive fan curve. Report those as bugs if Legate should have refused the value.
