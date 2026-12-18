## What and why

<!-- What this changes and the problem it solves. Link the issue: "Closes #123". -->

## Hardware testing

<!-- Delete the lines that do not apply. -->

- Tested on: model, BIOS, controller firmware, distro and kernel
- Not tested on hardware: what still needs a check before release
- No hardware paths touched

## Checklist

- [ ] `pnpm exec tsc --noEmit && pnpm run build && node tests/test-ui.mjs && python3 -m unittest` passes
- [ ] Tests added or updated for backend changes
- [ ] `CHANGELOG.md` has a line under `## [Unreleased]` for user-visible changes
- [ ] Docs updated (README, FAN.md, `docs/`) where behaviour changed
- [ ] No Lenovo binaries, decompiled code or device identifiers committed
