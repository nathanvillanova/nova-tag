"""Local Lidarr discovery and API connection diagnostics."""

from __future__ import annotations

from contextlib import suppress
from dataclasses import dataclass
import copy
import json
import os
from pathlib import Path
import tempfile
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET
from collections.abc import Callable


@dataclass(frozen=True)
class LidarrConnection:
    """A discovered local Lidarr instance; the API key is never displayed."""

    base_url: str
    api_key: str
    config_path: Path


@dataclass(frozen=True)
class LidarrConnectionTest:
    """Safe, user-facing result of a Lidarr system-status request."""

    success: bool
    message: str
    version: str | None = None
    instance_name: str | None = None


def _config_candidates(environment: dict[str, str] | None = None) -> tuple[Path, ...]:
    values = os.environ if environment is None else environment
    candidates: list[Path] = []
    program_data = values.get("PROGRAMDATA")
    local_app_data = values.get("LOCALAPPDATA")
    if program_data:
        candidates.append(Path(program_data) / "Lidarr" / "config.xml")
    if local_app_data:
        candidates.append(Path(local_app_data) / "Lidarr" / "config.xml")
    if os.name == "nt":
        candidates.append(Path("C:/ProgramData/Lidarr/config.xml"))
    return tuple(dict.fromkeys(candidates))


def _xml_value(root: ET.Element, name: str, default: str = "") -> str:
    wanted = name.casefold()
    for element in root.iter():
        if element.tag.casefold() == wanted and element.text:
            return element.text.strip()
    return default


def discover_lidarr(
    *,
    environment: dict[str, str] | None = None,
    config_paths: tuple[Path, ...] | None = None,
) -> LidarrConnection | None:
    """Find a standard local Lidarr config and derive its local API endpoint."""
    for path in config_paths or _config_candidates(environment):
        try:
            xml_data = path.read_bytes()
            if (
                len(xml_data) > 1024 * 1024
                or b"<!DOCTYPE" in xml_data.upper()
                or b"<!ENTITY" in xml_data.upper()
            ):
                continue
            root = ET.fromstring(xml_data)  # noqa: S314 - DTDs/entities are rejected and input is size-limited.
        except (OSError, ET.ParseError):
            continue
        api_key = _xml_value(root, "ApiKey")
        port_text = _xml_value(root, "Port", "8686")
        if not api_key or not port_text.isdigit():
            continue
        port = int(port_text)
        if not 1 <= port <= 65535:
            continue
        url_base = _xml_value(root, "UrlBase").strip("/")
        base_url = f"http://127.0.0.1:{port}"
        if url_base:
            base_url += f"/{url_base}"
        return LidarrConnection(base_url, api_key, path)
    return None


def check_lidarr_connection(
    connection: LidarrConnection,
    *,
    opener: Callable = urlopen,
    timeout: float = 5.0,
) -> LidarrConnectionTest:
    """Call Lidarr's authenticated system-status endpoint with a short timeout."""
    parsed = urlsplit(connection.base_url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return LidarrConnectionTest(False, "The detected Lidarr address is invalid.")
    endpoint = connection.base_url.rstrip("/") + "/api/v1/system/status"
    request = Request(  # noqa: S310 - URL scheme and host are validated before construction.
        endpoint,
        headers={
            "X-Api-Key": connection.api_key,
            "Accept": "application/json",
            "User-Agent": "NovaTag-Lidarr-Integration",
        },
    )
    try:
        with opener(request, timeout=timeout) as response:
            payload = response.read(1024 * 1024 + 1)
        if len(payload) > 1024 * 1024:
            return LidarrConnectionTest(
                False, "Lidarr returned an unexpectedly large response."
            )
        data = json.loads(payload.decode("utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("version"), str):
            return LidarrConnectionTest(
                False, "Lidarr responded, but its status data was not recognised."
            )
        return LidarrConnectionTest(
            True,
            "Connected to Lidarr successfully.",
            data.get("version"),
            data.get("instanceName")
            if isinstance(data.get("instanceName"), str)
            else None,
        )
    except HTTPError as error:
        if error.code in {401, 403}:
            message = "Lidarr rejected the API key. Check the key in Lidarr settings."
        else:
            message = f"Lidarr returned HTTP {error.code}."
        return LidarrConnectionTest(False, message)
    except (URLError, TimeoutError, OSError):
        return LidarrConnectionTest(
            False,
            "Nova Tag could not reach Lidarr. Check that Lidarr is running and listening on this PC.",
        )
    except (UnicodeDecodeError, json.JSONDecodeError):
        return LidarrConnectionTest(
            False, "Lidarr returned an invalid status response."
        )


LIDARR_MANAGED_NOTIFICATION_NAME = "Nova Tag (managed)"


@dataclass(frozen=True)
class LidarrScriptSetupResult:
    """Safe outcome of registering Nova Tag as a Lidarr custom script."""

    success: bool
    message: str
    notification_id: int | None = None
    created: bool = False


def _api_request(
    connection: LidarrConnection,
    method: str,
    endpoint: str,
    *,
    payload: dict | None = None,
    opener: Callable = urlopen,
    timeout: float = 10.0,
) -> object:
    """Make an authenticated JSON request without exposing the API key in errors."""
    parsed = urlsplit(connection.base_url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("The detected Lidarr address is invalid.")
    request = Request(  # noqa: S310 - URL scheme and host are validated before construction.
        connection.base_url.rstrip("/") + endpoint,
        data=(json.dumps(payload).encode("utf-8") if payload is not None else None),
        headers={
            "X-Api-Key": connection.api_key,
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "NovaTag-Lidarr-Integration",
        },
        method=method,
    )
    try:
        with opener(request, timeout=timeout) as response:
            raw = response.read(2 * 1024 * 1024 + 1)
        if len(raw) > 2 * 1024 * 1024:
            raise ValueError("Lidarr returned an unexpectedly large API response.")
        if not raw:
            return None
        return json.loads(raw.decode("utf-8"))
    except HTTPError as error:
        if error.code in {401, 403}:
            raise RuntimeError(
                "Lidarr rejected the API key during integration setup."
            ) from None
        detail = ""
        with suppress(OSError):
            detail = error.read(2048).decode("utf-8", errors="replace")
        raise RuntimeError(
            f"Lidarr API request failed with HTTP {error.code}."
            + (f" Details: {detail}" if detail else "")
        ) from None
    except (URLError, TimeoutError, OSError) as error:
        raise RuntimeError(f"Could not communicate with Lidarr: {error}") from None
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise RuntimeError(
            "Lidarr returned an invalid JSON response during setup."
        ) from None


def _is_custom_script_resource(resource: dict) -> bool:
    values = (
        resource.get("implementation"),
        resource.get("implementationName"),
        resource.get("name"),
    )
    normalized = {
        "".join(character for character in str(value).casefold() if character.isalnum())
        for value in values
        if value is not None
    }
    return "customscript" in normalized


def _set_notification_field(resource: dict, field_name: str, value: str) -> bool:
    fields = resource.get("fields")
    if not isinstance(fields, list):
        return False
    wanted = field_name.casefold()
    for field in fields:
        if isinstance(field, dict) and str(field.get("name", "")).casefold() == wanted:
            field["value"] = value
            return True
    return False


def ensure_lidarr_custom_script(
    connection: LidarrConnection,
    script_path: str | Path,
    *,
    opener: Callable = urlopen,
) -> LidarrScriptSetupResult:
    """Create or update only Nova Tag's own managed Lidarr Custom Script entry."""
    path = str(Path(script_path).resolve())
    schema = _api_request(
        connection, "GET", "/api/v1/notification/schema", opener=opener
    )
    notifications = _api_request(
        connection, "GET", "/api/v1/notification", opener=opener
    )
    if not isinstance(schema, list) or not isinstance(notifications, list):
        return LidarrScriptSetupResult(
            False, "Lidarr returned an unrecognised notification schema."
        )
    template = next(
        (
            item
            for item in schema
            if isinstance(item, dict) and _is_custom_script_resource(item)
        ),
        None,
    )
    if template is None:
        return LidarrScriptSetupResult(
            False,
            "This Lidarr version did not advertise the Custom Script integration.",
        )

    existing = next(
        (
            item
            for item in notifications
            if isinstance(item, dict)
            and item.get("name") == LIDARR_MANAGED_NOTIFICATION_NAME
            and _is_custom_script_resource(item)
        ),
        None,
    )
    resource = copy.deepcopy(existing if existing is not None else template)
    resource["name"] = LIDARR_MANAGED_NOTIFICATION_NAME
    if not _set_notification_field(resource, "Path", path):
        return LidarrScriptSetupResult(
            False,
            "Lidarr's Custom Script schema did not contain the expected Path field.",
        )
    # Lidarr no longer supports custom-script arguments; keep the schema's field empty.
    _set_notification_field(resource, "Arguments", "")
    resource["onReleaseImport"] = True
    resource["onUpgrade"] = True

    if existing is not None:
        notification_id = existing.get("id")
        if not isinstance(notification_id, int):
            return LidarrScriptSetupResult(
                False, "The existing managed Lidarr entry has no valid ID."
            )
        resource["enable"] = True
        _api_request(
            connection,
            "PUT",
            f"/api/v1/notification/{notification_id}?forceSave=true",
            payload=resource,
            opener=opener,
        )
        saved_id = notification_id
        created = False
    else:
        # Lidarr's CreateProvider endpoint runs a Custom Script test during POST,
        # even when the submitted resource is disabled. Never point that implicit
        # validation at the real wake script: use a short-lived, harmless success
        # script for creation, then replace its path with the real launcher via PUT.
        resource["enable"] = False
        check_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="ascii",
                newline="",
                prefix=".novatag-lidarr-registration-",
                suffix=".bat",
                dir=str(Path(path).parent),
                delete=False,
            ) as check_script:
                check_script.write(
                    "@echo off\r\n"
                    "echo Nova Tag registration preflight succeeded.\r\n"
                    "exit /b 0\r\n"
                )
                check_path = Path(check_script.name)
            if not _set_notification_field(resource, "Path", str(check_path)):
                raise RuntimeError("Lidarr's Custom Script schema lost its Path field.")
            saved = _api_request(
                connection,
                "POST",
                "/api/v1/notification?forceSave=true",
                payload=resource,
                opener=opener,
            )
        finally:
            if check_path is not None:
                with suppress(OSError):
                    check_path.unlink(missing_ok=True)

        saved_id = saved.get("id") if isinstance(saved, dict) else None
        if not isinstance(saved_id, int):
            return LidarrScriptSetupResult(
                False, "Lidarr did not confirm the initial Custom Script registration."
            )
        # The real path is restored only after the harmless registration test passed.
        if not _set_notification_field(resource, "Path", path):
            raise RuntimeError("Lidarr's Custom Script schema lost its Path field.")
        resource["id"] = saved_id
        resource["enable"] = True
        _api_request(
            connection,
            "PUT",
            f"/api/v1/notification/{saved_id}?forceSave=true",
            payload=resource,
            opener=opener,
        )
        created = True

    if not isinstance(saved_id, int):
        return LidarrScriptSetupResult(
            False, "Lidarr did not confirm the saved Custom Script registration."
        )
    action = "created" if created else "updated"
    return LidarrScriptSetupResult(
        True,
        f"Nova Tag's Lidarr integration was {action}. Release Import and Upgrade events are enabled.",
        saved_id,
        created,
    )


def test_lidarr_custom_script(
    connection: LidarrConnection,
    notification_id: int,
    *,
    opener: Callable = urlopen,
) -> tuple[bool, str]:
    """Ask Lidarr to execute the managed script's Test event as its service identity."""
    resource = _api_request(
        connection,
        "GET",
        f"/api/v1/notification/{notification_id}",
        opener=opener,
    )
    if not isinstance(resource, dict):
        return (
            False,
            "Lidarr could not read back the managed Custom Script configuration.",
        )
    try:
        _api_request(
            connection,
            "POST",
            "/api/v1/notification/test?forceTest=true",
            payload=resource,
            opener=opener,
        )
    except RuntimeError as error:
        return False, str(error)
    return True, "Lidarr's Custom Script test completed successfully."


def disable_lidarr_custom_script(
    connection: LidarrConnection,
    notification_id: int,
    *,
    opener: Callable = urlopen,
) -> str:
    """Disable the managed notification after a failed test to prevent live event runs."""
    resource = _api_request(
        connection,
        "GET",
        f"/api/v1/notification/{notification_id}",
        opener=opener,
    )
    if not isinstance(resource, dict):
        raise TypeError(
            "Lidarr did not return the managed notification for safe disable."
        )
    resource["enable"] = False
    _api_request(
        connection,
        "PUT",
        f"/api/v1/notification/{notification_id}?forceSave=true",
        payload=resource,
        opener=opener,
    )
    return "The Nova Tag notification was disabled because its test failed; it will not run on live imports."


def get_lidarr_script_diagnostics(
    connection: LidarrConnection,
    *,
    opener: Callable = urlopen,
) -> str:
    """Retrieve Lidarr's own Custom Script process output through its authenticated API."""
    matching: list[str] = []
    markers = ("customscript", "external script", "script output", "script exited")
    launcher_output_markers = (
        "novatag",
        "nova tag",
        "not recognized",
        "cannot find",
        "could not find",
        "access is denied",
        "success:",
        "error:",
    )
    for level in ("debug", "error"):
        payload = _api_request(
            connection,
            "GET",
            f"/api/v1/log?page=1&pageSize=200&sortDirection=descending&level={level}",
            opener=opener,
        )
        records = payload.get("records", []) if isinstance(payload, dict) else []
        if not isinstance(records, list):
            continue
        for record in reversed(records):
            if not isinstance(record, dict):
                continue
            message = str(record.get("message") or "")
            logger = str(record.get("logger") or "")
            exception = str(record.get("exception") or "")
            combined = " ".join((logger, message, exception))
            folded_message = message.casefold()
            is_launcher_process_output = logger.casefold() == "cmd.exe" and any(
                marker in folded_message for marker in launcher_output_markers
            )
            if (
                not any(marker in combined.casefold() for marker in markers)
                and not is_launcher_process_output
            ):
                continue
            timestamp = str(record.get("time") or "")
            matching.append(
                f"{timestamp} [{level.upper()}] {logger}: {message}"
                + (f"\n{exception}" if exception else "")
            )
    if not matching:
        return (
            "Lidarr's log API returned no Custom Script process details. "
            "Temporarily set Lidarr Settings > General > Log Level to Debug, "
            "retry the script test, and Nova Tag will retrieve the captured output."
        )
    return "\n".join(matching[-80:])


@dataclass(frozen=True)
class LidarrScriptRemovalResult:
    """Safe outcome of removing Nova Tag's managed Lidarr registration."""

    success: bool
    message: str
    removed: bool = False


def remove_lidarr_custom_script(
    connection: LidarrConnection,
    *,
    opener: Callable = urlopen,
) -> LidarrScriptRemovalResult:
    """Delete only the explicitly named Nova Tag Custom Script entry."""
    notifications = _api_request(
        connection, "GET", "/api/v1/notification", opener=opener
    )
    if not isinstance(notifications, list):
        return LidarrScriptRemovalResult(
            False, "Lidarr returned an unrecognised notification list."
        )
    managed = [
        item
        for item in notifications
        if isinstance(item, dict)
        and item.get("name") == LIDARR_MANAGED_NOTIFICATION_NAME
        and _is_custom_script_resource(item)
    ]
    if not managed:
        return LidarrScriptRemovalResult(
            True,
            "No Nova Tag managed Lidarr connection was found; nothing needed removal.",
        )
    if len(managed) > 1:
        return LidarrScriptRemovalResult(
            False,
            "More than one Nova Tag managed entry was found. Nothing was deleted; please review Lidarr's connections.",
        )
    notification_id = managed[0].get("id")
    if not isinstance(notification_id, int):
        return LidarrScriptRemovalResult(
            False,
            "The Nova Tag managed entry has no valid Lidarr ID; nothing was deleted.",
        )
    _api_request(
        connection,
        "DELETE",
        f"/api/v1/notification/{notification_id}",
        opener=opener,
    )
    return LidarrScriptRemovalResult(
        True,
        "Nova Tag's managed Lidarr connection was removed. Other Lidarr connections were left untouched.",
        True,
    )
