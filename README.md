# VDCM Logo Scheduler

This app authenticates to VDCM REST API and continuously toggles a target logo:

- At top of hour (or minute): set `display` to `FadedShow`
- After configurable delay: set `display` to `FadedHide`

It checks **all** `LinearTranscodeServices` and **all** `LinearEncodeServices`, finds every service containing the requested `logoName`, and patches only the Logos sub-resource:

- `PATCH /api/v2/LinearTranscodeServices/{id}/Logos`
- `PATCH /api/v2/LinearEncodeServices/{id}/Logos`

## Install

```bash
uv sync
```

## Run (CLI args)

```bash
uv run main.py \
	--host 10.90.245.125 \
	--port 8443 \
	--username xxxxx \
	--password xxxxx \
	--logo-name logo_1 \
	--logo-name "transparent sample logo" \
	--cadence hour \
	--preroll-seconds 10 \
	--visible-seconds 5
```

## Run (environment variables)

```bash
export VDCM_HOST=10.90.245.125
export VDCM_PORT=8443
export VDCM_USERNAME=xxxxx
export VDCM_PASSWORD=xxxxx
export VDCM_LOGO_NAME=logo_1,transparent sample logo
export VDCM_CADENCE=hour
export VDCM_PREROLL_SECONDS=10
export VDCM_VISIBLE_SECONDS=5
export VDCM_TIMEOUT_SECONDS=10

uv run main.py
```

## Useful options

- `--dry-run`: discover targets and prepare payloads without PATCH requests
- `--once`: run one schedule cycle and exit
- `--verify-ssl`: enable TLS certificate verification

By default, SSL verification is disabled so self-signed certificates are allowed.

## Notes

- `--preroll-seconds` controls how many seconds *before* top-of-cadence discovery runs and `FadedShow` is applied.
- `--visible-seconds` is counted from top-of-cadence (top of minute/hour). `FadedHide` fires at `boundary + visible-seconds`.
- **Token refresh**: If the API token expires (typically 10 minutes), the app automatically re-authenticates and retries the request.
- Matching mode is exact case-insensitive by `logoName`.
- CLI args override environment values.

## Production build (PyInstaller)

**IMPORTANT: Build on the target Linux machine or in a matching Linux container.**

Build a single-file binary:

```bash
./scripts/build_release.sh
```

Output binary:

- `dist/vdcm-logo-scheduler`

Critical:

- Must build on **Linux** (not macOS or Windows).
- Must match target CPU architecture: `x86_64` (Intel/AMD) or `aarch64` (ARM64).
- The binary built on one OS/architecture will not run on another.

## Linux service deployment (systemd)

The deploy script installs to `/opt/vdcm-logo-branding-every-hour`, configures a systemd service, and runs it as:

- `User=dcm`
- `Group=dcm`
- `Restart=always`

### Install or update service arguments

Re-run this command any time to update arguments. The service will be restarted with new values.

```bash
sudo ./scripts/deploy_systemd.sh \
	--host 10.90.245.125 --port 8443 --username xxxxx --password xxxxx \
	--logo-name "transparent sample logo" --logo-name watermark \
	--cadence minute --preroll-seconds 6 --visible-seconds 6
```

Optional deploy flags:

- `--binary /path/to/vdcm-logo-scheduler` to use a custom built binary
- `--install-dir /opt/vdcm-logo-branding-every-hour` to override install path

### Uninstall service

```bash
sudo ./scripts/deploy_systemd.sh --uninstall
```

This removes:

- service `vdcm-logo-branding-every-hour.service`
- folder `/opt/vdcm-logo-branding-every-hour`

### Service operations

```bash
sudo systemctl status vdcm-logo-branding-every-hour.service --no-pager
sudo journalctl -u vdcm-logo-branding-every-hour.service -f
```

