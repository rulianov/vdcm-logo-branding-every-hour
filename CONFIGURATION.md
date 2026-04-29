# VDCM Logo Scheduler Configuration

## Overview

This application controls the logo `display` parameter in vDCM so selected logos can be shown on a schedule:

- at the top of every hour, or
- at the top of every minute

The scheduler runs as a Linux service on the vDCM host and communicates with vDCM through the REST API.

Important limitations:

- Supported: `LinearTranscodeServices`
- Supported: `LinearEncodeServices`
- Not supported: `ABR Transcoding`
- Not supported: `ABR Encoding`

The script does not create logo configuration in vDCM. It only changes the existing logo `display` state for logos that are already configured on services.

## Prerequisites

Before enabling the service, make sure all of the following are true:

- The logo image is uploaded to the vDCM Media Library.
- The required services are already configured to use that logo.
- The logo is configured with `Show by default = Off`.
- A valid vDCM REST API account is available.
- The Linux host has a `dcm` user and `dcm` group, because the service runs under that account.

## Step 1: Upload the Logo to vDCM

In the vDCM UI, go to:

- `Configuration -> Node -> Media`

Upload the logo image.

![Media library upload](image-1.png)

Set:

- `Show by default = Off`

This is important because the scheduler is expected to control logo visibility.

## Step 2: Configure Logo Insertion on Services

In the vDCM UI, go to:

- `Settings -> Video -> Media`

Attach the uploaded logo to each service that should be controlled by the scheduler.

![Service logo configuration](image-2.png)

Notes:

- The script only updates the `display` parameter for already configured logos.
- If logo insertion is not configured on a service, the script will not add it.
- The script looks for one or more logo names supplied at runtime.
- If a service does not contain any of the requested logo names, that service is skipped.

## Step 3: Build the Production Binary

Build the binary on the target Linux machine, or in a matching Linux container.

From the project root:

```bash
./scripts/build_release.sh
```

This produces:

```bash
dist/vdcm-logo-scheduler
```

Important:

- Do not build on macOS if the binary will run on Linux.
- Build for the correct CPU architecture of the target host.

## Step 4: Deploy the Scheduler as a Linux Service

Run the deploy script from the project root.

Example:

```bash
sudo ./scripts/deploy_systemd.sh \
	--host localhost \
	--port 8443 \
	--username xxxxx \
	--password xxxxx \
	--logo-name "brand" \
	--cadence hour \
	--preroll-seconds 6 \
	--visible-seconds 10
```

What this does:

- copies the binary into `/opt/vdcm-logo-branding-every-hour`
- creates or updates the systemd service
- configures the service to run as `User=dcm` and `Group=dcm`
- stores the runtime arguments for future updates
- restarts the service with the new configuration

You can run the same deploy command again later with different arguments. The service configuration will be updated.

## Runtime Parameters

Common parameters:

- `--host`: vDCM REST API host
- `--port`: vDCM REST API port
- `--username`: REST API username
- `--password`: REST API password
- `--logo-name`: target logo name; repeat this option to control multiple logos
- `--cadence`: `hour` or `minute`
- `--preroll-seconds`: how many seconds before the top of the hour/minute the logo is shown
- `--visible-seconds`: how many seconds after the top of the hour/minute the logo stays visible before hide is applied

Example with multiple logo names:

```bash
sudo ./scripts/deploy_systemd.sh \
	--host localhost \
	--port 8443 \
	--username xxxxx \
	--password xxxxx \
	--logo-name "transparent sample logo" \
	--logo-name watermark \
	--cadence minute \
	--preroll-seconds 6 \
	--visible-seconds 6
```

## Authentication Behavior

Use credentials for a vDCM account that is allowed to call the REST API.

The script authenticates at startup and automatically renews the token if it expires during operation.

## Service Management

Check service status:

```bash
sudo systemctl status vdcm-logo-branding-every-hour.service --no-pager
```

Follow logs:

```bash
sudo journalctl -u vdcm-logo-branding-every-hour.service -f
```

## Uninstall

To stop and remove the service:

```bash
sudo ./scripts/deploy_systemd.sh --uninstall
```

This removes:

- the systemd service
- the install directory `/opt/vdcm-logo-branding-every-hour`

## Troubleshooting

If the service does not start:

- confirm the binary was built on Linux
- confirm the binary matches the target CPU architecture
- confirm user `dcm` and group `dcm` exist on the host
- confirm the vDCM REST API credentials are correct
- confirm the selected services already have the requested logo names configured




