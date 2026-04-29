#!/usr/bin/env python3

from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import requests
from requests import Response
from requests.exceptions import RequestException
import urllib3
from urllib3.exceptions import InsecureRequestWarning

urllib3.disable_warnings(InsecureRequestWarning)

DEFAULT_TIMEOUT_SECONDS = 10
DEFAULT_CADENCE = "hour"
DEFAULT_PREROLL_SECONDS = 10
DEFAULT_VISIBLE_SECONDS = 5

DISPLAY_SHOW = "FadedShow"
DISPLAY_HIDE = "FadedHide"

LOGGER = logging.getLogger("vdcm-logo-scheduler")


class ApiError(RuntimeError):
    """Raised when the REST API returns an error or cannot be reached."""


class ConfigurationError(ValueError):
    """Raised when required configuration values are missing or invalid."""


@dataclass(frozen=True)
class ServiceRef:
    service_type: str
    service_id: str
    matched_logo_names: list[str]


@dataclass(frozen=True)
class AppConfig:
    host: str
    port: int
    username: str
    password: str
    logo_names: list[str]
    cadence: str
    preroll_seconds: int
    visible_seconds: int
    timeout_seconds: int
    verify_ssl: bool
    once: bool
    dry_run: bool


class VdcmClient:
    def __init__(
        self,
        host: str,
        port: int,
        username: str,
        password: str,
        timeout_seconds: int,
        verify_ssl: bool,
    ) -> None:
        self.base_url = f"https://{host}:{port}"
        self.username = username
        self.password = password
        self.timeout_seconds = timeout_seconds
        self.verify_ssl = verify_ssl
        self.token: str | None = None
        self.session = requests.Session()

    def authenticate(self) -> None:
        payload = {"login": self.username, "password": self.password}
        response = self._raw_request(
            method="POST",
            path="/api/authenticate",
            json_body=payload,
            expected_status={200},
            use_auth=False,
        )
        body = self._parse_json(response, "authenticate")
        token = body.get("token")
        if not isinstance(token, str) or not token:
            raise ApiError(
                "Authentication succeeded but response did not contain a valid token."
            )
        self.token = token
        LOGGER.info("Authenticated successfully.")

    def get_all_linear_encode_services(self) -> list[dict[str, Any]]:
        response = self._raw_request(
            method="GET",
            path="/api/v2/LinearEncodeServices",
            expected_status={200},
            use_auth=True,
        )
        body = self._parse_json(response, "get LinearEncodeServices")
        services = body.get("LinearEncodeServices", [])
        if not isinstance(services, list):
            raise ApiError(
                "Unexpected response format for /api/v2/LinearEncodeServices."
            )
        return services

    def get_all_linear_transcode_services(self) -> list[dict[str, Any]]:
        response = self._raw_request(
            method="GET",
            path="/api/v2/LinearTranscodeServices",
            expected_status={200},
            use_auth=True,
        )
        body = self._parse_json(response, "get LinearTranscodeServices")
        services = body.get("LinearTranscodeServices", [])
        if not isinstance(services, list):
            raise ApiError(
                "Unexpected response format for /api/v2/LinearTranscodeServices."
            )
        return services

    def get_service_logos(self, service_type: str, service_id: str) -> dict[str, Any]:
        path = f"/api/v2/{service_type}/{service_id}/Logos"
        response = self._raw_request(
            method="GET",
            path=path,
            expected_status={200},
            use_auth=True,
        )
        body = self._parse_json(response, f"get logos for {service_type}/{service_id}")
        if not isinstance(body, dict):
            raise ApiError(f"Unexpected response format for {path}.")
        return body

    def patch_service_logos(
        self, service_type: str, service_id: str, payload: dict[str, Any]
    ) -> None:
        path = f"/api/v2/{service_type}/{service_id}/Logos"
        self._raw_request(
            method="PATCH",
            path=path,
            json_body=payload,
            expected_status={202},
            use_auth=True,
        )

    def _raw_request(
        self,
        method: str,
        path: str,
        expected_status: set[int],
        use_auth: bool,
        json_body: dict[str, Any] | None = None,
        _retry_count: int = 0,
    ) -> Response:
        url = f"{self.base_url}{path}"
        headers = {"Accept": "application/json"}
        if use_auth:
            if not self.token:
                raise ApiError("No auth token available. Call authenticate() first.")
            headers["Authorization"] = self.token

        try:
            response = self.session.request(
                method=method,
                url=url,
                headers=headers,
                json=json_body,
                timeout=self.timeout_seconds,
                verify=self.verify_ssl,
            )
        except RequestException as exc:
            raise ApiError(f"Request failed for {method} {url}: {exc}") from exc

        # Handle token expiration: if we get 401, re-authenticate and retry once
        if response.status_code == 401 and use_auth and _retry_count == 0:
            LOGGER.info("Token expired (401). Re-authenticating...")
            try:
                self.authenticate()
                return self._raw_request(
                    method=method,
                    path=path,
                    expected_status=expected_status,
                    use_auth=use_auth,
                    json_body=json_body,
                    _retry_count=1,
                )
            except ApiError:
                # Re-auth failed, let error handling below take over
                pass

        if response.status_code not in expected_status:
            body_preview = _safe_response_text(response)
            raise ApiError(
                f"Unexpected status {response.status_code} for {method} {url}. "
                f"Expected {sorted(expected_status)}. Response: {body_preview}"
            )
        return response

    @staticmethod
    def _parse_json(response: Response, action: str) -> dict[str, Any]:
        try:
            payload = response.json()
        except ValueError as exc:
            raise ApiError(f"Failed to parse JSON for {action}.") from exc
        if not isinstance(payload, dict):
            raise ApiError(
                f"Unexpected JSON type for {action}: {type(payload).__name__}"
            )
        return payload


def _safe_response_text(response: Response, max_chars: int = 1000) -> str:
    text = response.text.strip()
    if not text:
        return "<empty>"
    if len(text) <= max_chars:
        return text
    return f"{text[:max_chars]}...(truncated)"


def _normalize_logo_name(value: str) -> str:
    return value.strip().lower()


def discover_target_services(
    client: VdcmClient, logo_names: list[str]
) -> list[ServiceRef]:
    normalized_targets = {_normalize_logo_name(n) for n in logo_names}

    transcode = client.get_all_linear_transcode_services()
    encode = client.get_all_linear_encode_services()

    targets: list[ServiceRef] = []
    targets.extend(
        _collect_service_matches(
            "LinearTranscodeServices", transcode, normalized_targets
        )
    )
    targets.extend(
        _collect_service_matches("LinearEncodeServices", encode, normalized_targets)
    )

    LOGGER.info(
        "Discovered services: transcode=%d encode=%d matches=%d",
        len(transcode),
        len(encode),
        len(targets),
    )
    return targets


def _collect_service_matches(
    service_type: str, services: list[dict[str, Any]], normalized_targets: set[str]
) -> list[ServiceRef]:
    matches: list[ServiceRef] = []
    for service in services:
        service_id = service.get("id")
        if not isinstance(service_id, str) or not service_id:
            continue

        processing = service.get("processing", {})
        if not isinstance(processing, dict):
            continue

        logos = processing.get("logos", [])
        if not isinstance(logos, list):
            continue

        matched_names: list[str] = []
        for logo in logos:
            if not isinstance(logo, dict):
                continue
            candidate = logo.get("logoName")
            if (
                isinstance(candidate, str)
                and _normalize_logo_name(candidate) in normalized_targets
            ):
                matched_names.append(candidate)

        if matched_names:
            matches.append(
                ServiceRef(
                    service_type=service_type,
                    service_id=service_id,
                    matched_logo_names=matched_names,
                )
            )
    return matches


def apply_display_to_targets(
    client: VdcmClient,
    targets: list[ServiceRef],
    logo_names: list[str],
    display_value: str,
    dry_run: bool,
) -> int:
    normalized_targets = {_normalize_logo_name(n) for n in logo_names}
    updated_services = 0

    for target in targets:
        logos_payload = client.get_service_logos(target.service_type, target.service_id)
        raw_logos = logos_payload.get("logos")
        if not isinstance(raw_logos, list):
            raise ApiError(
                f"Invalid logos payload for {target.service_type}/{target.service_id}: 'logos' field is missing or not a list."
            )

        matched = 0
        updated_logos: list[dict[str, Any]] = []
        for logo in raw_logos:
            if not isinstance(logo, dict):
                updated_logos.append(logo)
                continue

            logo_copy = dict(logo)
            candidate = logo_copy.get("logoName")
            if (
                isinstance(candidate, str)
                and _normalize_logo_name(candidate) in normalized_targets
            ):
                logo_copy["display"] = display_value
                matched += 1
            updated_logos.append(logo_copy)

        if matched == 0:
            LOGGER.warning(
                "No matching logos left in %s/%s during patch stage.",
                target.service_type,
                target.service_id,
            )
            continue

        patch_payload: dict[str, Any] = {"logos": updated_logos}
        if "timeCodeBurnIn" in logos_payload:
            patch_payload["timeCodeBurnIn"] = logos_payload["timeCodeBurnIn"]

        if dry_run:
            LOGGER.info(
                "DRY-RUN: Would PATCH %s/%s/Logos to set display=%s for %d logo(s).",
                target.service_type,
                target.service_id,
                display_value,
                matched,
            )
        else:
            client.patch_service_logos(
                target.service_type, target.service_id, patch_payload
            )
            LOGGER.info(
                "Patched %s/%s/Logos to display=%s for %d logo(s).",
                target.service_type,
                target.service_id,
                display_value,
                matched,
            )

        updated_services += 1

    return updated_services


def compute_next_schedule(
    cadence: str, preroll_seconds: int, now: datetime | None = None
) -> tuple[datetime, datetime]:
    if now is None:
        now = datetime.now()

    if cadence == "hour":
        boundary = now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    elif cadence == "minute":
        boundary = now.replace(second=0, microsecond=0) + timedelta(minutes=1)
    else:
        raise ConfigurationError(f"Unsupported cadence: {cadence}")

    trigger = boundary - timedelta(seconds=preroll_seconds)
    return trigger, boundary


def sleep_until(target_time: datetime, stop_flag: "StopFlag") -> bool:
    while not stop_flag.stop_requested:
        now = datetime.now()
        remaining = (target_time - now).total_seconds()
        if remaining <= 0:
            return True
        time.sleep(min(remaining, 0.25))
    return False


class StopFlag:
    def __init__(self) -> None:
        self.stop_requested = False


def parse_args() -> AppConfig:
    parser = argparse.ArgumentParser(
        description="Toggle matching VDCM logos to FadedShow on schedule, then back to FadedHide.",
    )
    parser.add_argument(
        "--host", default=os.getenv("VDCM_HOST"), help="REST API host (env: VDCM_HOST)"
    )
    parser.add_argument(
        "--port",
        type=int,
        default=_env_int("VDCM_PORT", 8443),
        help="REST API port (env: VDCM_PORT)",
    )
    parser.add_argument(
        "--username",
        default=os.getenv("VDCM_USERNAME"),
        help="REST API username (env: VDCM_USERNAME)",
    )
    parser.add_argument(
        "--password",
        default=os.getenv("VDCM_PASSWORD"),
        help="REST API password (env: VDCM_PASSWORD)",
    )
    parser.add_argument(
        "--logo-name",
        dest="logo_names",
        action="append",
        default=None,
        metavar="NAME",
        help="Target logo name (repeatable). Env: VDCM_LOGO_NAME (comma-separated).",
    )
    parser.add_argument(
        "--cadence",
        choices=["hour", "minute"],
        default=os.getenv("VDCM_CADENCE", DEFAULT_CADENCE),
        help="Schedule cadence: hour or minute (env: VDCM_CADENCE)",
    )
    parser.add_argument(
        "--preroll-seconds",
        type=int,
        default=_env_int("VDCM_PREROLL_SECONDS", DEFAULT_PREROLL_SECONDS),
        help="How many seconds before top-of-cadence to start discovery (env: VDCM_PREROLL_SECONDS)",
    )
    parser.add_argument(
        "--visible-seconds",
        type=int,
        default=_env_int("VDCM_VISIBLE_SECONDS", DEFAULT_VISIBLE_SECONDS),
        help="Delay between FadedShow and FadedHide (env: VDCM_VISIBLE_SECONDS)",
    )
    parser.add_argument(
        "--timeout-seconds",
        type=int,
        default=_env_int("VDCM_TIMEOUT_SECONDS", DEFAULT_TIMEOUT_SECONDS),
        help="HTTP request timeout in seconds (env: VDCM_TIMEOUT_SECONDS)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Discover and prepare payloads without PATCH calls.",
    )
    parser.add_argument(
        "--once", action="store_true", help="Run one scheduled cycle and exit."
    )
    parser.add_argument(
        "--verify-ssl",
        action="store_true",
        help="Enable TLS certificate verification. Disabled by default for self-signed certs.",
    )

    args = parser.parse_args()

    if not args.host:
        raise ConfigurationError("Missing host. Use --host or VDCM_HOST.")
    if not args.username:
        raise ConfigurationError("Missing username. Use --username or VDCM_USERNAME.")
    if not args.password:
        raise ConfigurationError("Missing password. Use --password or VDCM_PASSWORD.")
    # Merge CLI --logo-name values with VDCM_LOGO_NAME env var (comma-separated)
    logo_names: list[str] = list(args.logo_names or [])
    env_logo_names = os.getenv("VDCM_LOGO_NAME", "")
    for part in env_logo_names.split(","):
        part = part.strip()
        if part:
            logo_names.append(part)
    # Deduplicate while preserving order
    seen: set[str] = set()
    deduped: list[str] = []
    for n in logo_names:
        key = n.strip().lower()
        if key not in seen:
            seen.add(key)
            deduped.append(n)
    logo_names = deduped
    if not logo_names:
        raise ConfigurationError(
            "Missing logo name. Use --logo-name or VDCM_LOGO_NAME."
        )
    if args.preroll_seconds < 0:
        raise ConfigurationError("--preroll-seconds must be >= 0.")
    if args.visible_seconds < 0:
        raise ConfigurationError("--visible-seconds must be >= 0.")
    if args.timeout_seconds <= 0:
        raise ConfigurationError("--timeout-seconds must be > 0.")

    return AppConfig(
        host=args.host,
        port=args.port,
        username=args.username,
        password=args.password,
        logo_names=logo_names,
        cadence=args.cadence,
        preroll_seconds=args.preroll_seconds,
        visible_seconds=args.visible_seconds,
        timeout_seconds=args.timeout_seconds,
        verify_ssl=args.verify_ssl,
        once=args.once,
        dry_run=args.dry_run,
    )


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ConfigurationError(
            f"Environment variable {name} must be an integer."
        ) from exc


def configure_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
    )


def run_scheduler(config: AppConfig) -> int:
    stop_flag = StopFlag()

    def _handle_signal(_signum: int, _frame: Any) -> None:
        LOGGER.info("Stop signal received. Finishing current operation and exiting.")
        stop_flag.stop_requested = True

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    client = VdcmClient(
        host=config.host,
        port=config.port,
        username=config.username,
        password=config.password,
        timeout_seconds=config.timeout_seconds,
        verify_ssl=config.verify_ssl,
    )

    client.authenticate()

    cycle = 0
    while not stop_flag.stop_requested:
        cycle += 1
        trigger_time, boundary_time = compute_next_schedule(
            config.cadence, config.preroll_seconds
        )

        now = datetime.now()
        if now < trigger_time:
            LOGGER.info(
                "Cycle %d: waiting until pre-roll at %s",
                cycle,
                trigger_time.isoformat(timespec="seconds"),
            )
            if not sleep_until(trigger_time, stop_flag):
                break
        else:
            LOGGER.info(
                "Cycle %d: already in pre-roll window, starting discovery immediately.",
                cycle,
            )

        targets = discover_target_services(client, config.logo_names)
        if not targets:
            LOGGER.warning(
                "No services found containing logoName in %s.", config.logo_names
            )

        LOGGER.info(
            "Cycle %d: pre-roll reached at %s. Applying %s.",
            cycle,
            datetime.now().isoformat(timespec="seconds"),
            DISPLAY_SHOW,
        )
        show_count = apply_display_to_targets(
            client, targets, config.logo_names, DISPLAY_SHOW, config.dry_run
        )
        LOGGER.info(
            "Cycle %d: %s applied to %d services.", cycle, DISPLAY_SHOW, show_count
        )

        hide_at = boundary_time + timedelta(seconds=config.visible_seconds)
        LOGGER.info(
            "Cycle %d: %s scheduled at %s (boundary + %ss).",
            cycle,
            DISPLAY_HIDE,
            hide_at.isoformat(timespec="seconds"),
            config.visible_seconds,
        )
        if not sleep_until(hide_at, stop_flag):
            break

        LOGGER.info("Cycle %d: applying %s.", cycle, DISPLAY_HIDE)
        hide_count = apply_display_to_targets(
            client, targets, config.logo_names, DISPLAY_HIDE, config.dry_run
        )
        LOGGER.info(
            "Cycle %d: %s applied to %d services.", cycle, DISPLAY_HIDE, hide_count
        )

        if config.once:
            LOGGER.info("Completed one cycle (--once). Exiting.")
            break

    return 0


def main() -> int:
    configure_logging()
    try:
        config = parse_args()
        LOGGER.info(
            "Starting with host=%s port=%d cadence=%s preroll=%ss visible=%ss dry_run=%s verify_ssl=%s",
            config.host,
            config.port,
            config.cadence,
            config.preroll_seconds,
            config.visible_seconds,
            config.dry_run,
            config.verify_ssl,
        )
        return run_scheduler(config)
    except ConfigurationError as exc:
        LOGGER.error("Configuration error: %s", exc)
        return 2
    except ApiError as exc:
        LOGGER.error("API error: %s", exc)
        return 1
    except Exception as exc:
        LOGGER.exception("Unhandled error: %s", exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
