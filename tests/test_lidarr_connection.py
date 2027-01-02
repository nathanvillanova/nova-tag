import json
from pathlib import Path
from urllib.error import HTTPError
from email.message import Message
from io import BytesIO

from novatag.lidarr_connection import (
    LidarrConnection,
    discover_lidarr,
    check_lidarr_connection,
)


def test_discover_lidarr_reads_port_url_base_and_api_key(tmp_path):
    config = tmp_path / "config.xml"
    config.write_text(
        "<Config><Port>8687</Port><UrlBase>/lidarr</UrlBase>"
        "<ApiKey>secret-key</ApiKey></Config>",
        encoding="utf-8",
    )

    result = discover_lidarr(config_paths=(config,))

    assert result is not None
    assert result.base_url == "http://127.0.0.1:8687/lidarr"
    assert result.api_key == "secret-key"
    assert result.config_path == config


def test_discover_lidarr_skips_missing_or_invalid_config(tmp_path):
    missing_key = tmp_path / "missing-key.xml"
    missing_key.write_text("<Config><Port>8686</Port></Config>", encoding="utf-8")
    invalid = tmp_path / "invalid.xml"
    invalid.write_text("<Config>", encoding="utf-8")

    assert discover_lidarr(config_paths=(invalid, missing_key)) is None


def test_lidarr_connection_test_sends_api_key_and_parses_status():
    captured = {}

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def read(self, _limit):
            return json.dumps({"version": "2.7.1", "instanceName": "Lidarr"}).encode()

    def opener(request, timeout):
        captured["url"] = request.full_url
        captured["key"] = request.get_header("X-api-key")
        captured["timeout"] = timeout
        return Response()

    connection = LidarrConnection("http://127.0.0.1:8686", "secret", Path("config.xml"))
    result = check_lidarr_connection(connection, opener=opener)

    assert result.success is True
    assert result.version == "2.7.1"
    assert result.instance_name == "Lidarr"
    assert captured["url"].endswith("/api/v1/system/status")
    assert captured["key"] == "secret"
    assert captured["timeout"] == 5.0


def test_lidarr_connection_test_reports_bad_api_key():
    connection = LidarrConnection("http://127.0.0.1:8686", "bad", Path("config.xml"))

    def opener(_request, timeout):
        raise HTTPError("http://127.0.0.1", 401, "Unauthorized", Message(), BytesIO())

    result = check_lidarr_connection(connection, opener=opener)

    assert result.success is False
    assert "API key" in result.message


def test_ensure_lidarr_custom_script_creates_managed_release_and_upgrade_entry(
    tmp_path,
):
    import json

    from novatag.lidarr_connection import ensure_lidarr_custom_script

    script = tmp_path / "Lidarr Custom Script.bat"
    script.write_text("@echo off\n", encoding="utf-8")
    captured = []
    schema = [
        {
            "name": "Custom Script",
            "implementation": "CustomScript",
            "implementationName": "Custom Script",
            "fields": [
                {"name": "Path", "value": ""},
                {"name": "Arguments", "value": ""},
            ],
            "onReleaseImport": False,
            "onUpgrade": False,
        }
    ]

    class Response:
        def __init__(self, payload):
            self.payload = payload

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def read(self, _limit):
            return json.dumps(self.payload).encode("utf-8")

    def opener(request, timeout):
        captured.append(request)
        if request.full_url.endswith("/api/v1/notification/schema"):
            return Response(schema)
        if request.full_url.endswith("/api/v1/notification"):
            return Response([])
        if request.full_url.endswith("/api/v1/notification?forceSave=true"):
            payload = json.loads(request.data.decode("utf-8"))
            assert payload["name"] == "Nova Tag (managed)"
            preflight_path = Path(payload["fields"][0]["value"])
            assert preflight_path.parent == script.parent
            assert preflight_path.name.startswith(".novatag-lidarr-registration-")
            assert preflight_path.suffix == ".bat"
            assert preflight_path.read_bytes().endswith(b"exit /b 0\r\n")
            assert payload["fields"][1]["value"] == ""
            assert payload["onReleaseImport"] is True
            assert payload["onUpgrade"] is True
            assert payload["enable"] is False
            return Response({**payload, "id": 42})
        if request.full_url.endswith("/api/v1/notification/42?forceSave=true"):
            payload = json.loads(request.data.decode("utf-8"))
            assert payload["fields"][0]["value"] == str(script.resolve())
            assert payload["enable"] is True
            return Response({**payload, "id": 42})
        raise AssertionError(request.full_url)

    connection = LidarrConnection("http://127.0.0.1:8686", "secret", Path("config.xml"))
    result = ensure_lidarr_custom_script(connection, script, opener=opener)

    assert result.success is True
    assert result.created is True
    assert result.notification_id == 42
    assert len(captured) == 4
    assert not list(tmp_path.glob(".novatag-lidarr-registration-*.bat"))


def test_ensure_lidarr_custom_script_updates_only_its_managed_entry(tmp_path):
    import json

    from novatag.lidarr_connection import ensure_lidarr_custom_script

    script = tmp_path / "Lidarr Custom Script.bat"
    script.touch()
    template = {
        "name": "Custom Script",
        "implementation": "CustomScript",
        "implementationName": "Custom Script",
        "fields": [{"name": "Path", "value": ""}],
        "onReleaseImport": False,
        "onUpgrade": False,
    }
    existing = {
        **template,
        "id": 17,
        "name": "Nova Tag (managed)",
        "fields": [{"name": "Path", "value": "C:/old/script.bat"}],
    }
    calls = []

    class Response:
        def __init__(self, payload):
            self.payload = payload

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def read(self, _limit):
            return json.dumps(self.payload).encode("utf-8")

    def opener(request, timeout):
        calls.append(request)
        if request.full_url.endswith("/notification/schema"):
            return Response([template])
        if request.full_url.endswith("/notification"):
            return Response([existing])
        if request.full_url.endswith("/notification/17?forceSave=true"):
            payload = json.loads(request.data.decode("utf-8"))
            assert payload["id"] == 17
            assert payload["fields"][0]["value"] == str(script.resolve())
            assert payload["enable"] is True
            return Response({**payload, "id": 17})
        raise AssertionError(request.full_url)

    connection = LidarrConnection("http://127.0.0.1:8686", "secret", Path("config.xml"))
    result = ensure_lidarr_custom_script(connection, script, opener=opener)

    assert result.success is True
    assert result.created is False
    assert result.notification_id == 17
    assert calls[-1].get_method() == "PUT"


def test_lidarr_custom_script_test_uses_test_endpoint():
    import json

    from novatag.lidarr_connection import test_lidarr_custom_script

    notification = {"id": 9, "name": "Nova Tag (managed)"}
    calls = []

    class Response:
        def __init__(self, payload):
            self.payload = payload

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def read(self, _limit):
            return (
                json.dumps(self.payload).encode("utf-8")
                if self.payload is not None
                else b""
            )

    def opener(request, timeout):
        calls.append(request)
        if request.full_url.endswith("/notification/9"):
            return Response(notification)
        if request.full_url.endswith("/notification/test?forceTest=true"):
            assert json.loads(request.data.decode("utf-8")) == notification
            return Response(None)
        raise AssertionError(request.full_url)

    connection = LidarrConnection("http://127.0.0.1:8686", "secret", Path("config.xml"))
    success, message = test_lidarr_custom_script(connection, 9, opener=opener)

    assert success is True
    assert "test completed successfully" in message
    assert len(calls) == 2


def test_remove_lidarr_custom_script_deletes_only_nova_tag_managed_entry():
    import json

    from novatag.lidarr_connection import remove_lidarr_custom_script

    notifications = [
        {"id": 3, "name": "Other notification", "implementation": "CustomScript"},
        {"id": 7, "name": "Nova Tag (managed)", "implementation": "CustomScript"},
    ]
    calls = []

    class Response:
        def __init__(self, payload=b""):
            self.payload = payload

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def read(self, _limit):
            return self.payload

    def opener(request, timeout):
        calls.append(request)
        if request.full_url.endswith("/api/v1/notification"):
            return Response(json.dumps(notifications).encode("utf-8"))
        if request.full_url.endswith("/api/v1/notification/7"):
            assert request.get_method() == "DELETE"
            return Response()
        raise AssertionError(request.full_url)

    connection = LidarrConnection("http://127.0.0.1:8686", "secret", Path("config.xml"))
    result = remove_lidarr_custom_script(connection, opener=opener)

    assert result.success is True
    assert result.removed is True
    assert len(calls) == 2
    assert calls[-1].full_url.endswith("/notification/7")


def test_remove_lidarr_custom_script_does_nothing_when_not_registered():
    from novatag.lidarr_connection import remove_lidarr_custom_script

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def read(self, _limit):
            return b"[]"

    def opener(request, timeout):
        assert request.get_method() == "GET"
        return Response()

    connection = LidarrConnection("http://127.0.0.1:8686", "secret", Path("config.xml"))
    result = remove_lidarr_custom_script(connection, opener=opener)

    assert result.success is True
    assert result.removed is False
    assert "nothing needed removal" in result.message


def test_lidarr_script_diagnostics_reads_debug_and_error_logs():
    import json

    from novatag.lidarr_connection import get_lidarr_script_diagnostics

    calls = []

    class Response:
        def __init__(self, payload):
            self.payload = payload

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def read(self, _limit):
            return json.dumps(self.payload).encode("utf-8")

    def opener(request, timeout):
        calls.append(request)
        if "level=debug" in request.full_url:
            return Response(
                {
                    "records": [
                        {
                            "time": "2026-12-27T21:40:00Z",
                            "level": "Debug",
                            "logger": "NzbDrone.Core.Notifications.CustomScript.CustomScript",
                            "message": "Script Output: launcher diagnostic",
                            "exception": None,
                        }
                    ]
                }
            )
        if "level=error" in request.full_url:
            return Response({"records": []})
        raise AssertionError(request.full_url)

    connection = LidarrConnection("http://127.0.0.1:8686", "secret", Path("config.xml"))
    result = get_lidarr_script_diagnostics(connection, opener=opener)

    assert "launcher diagnostic" in result
    assert len(calls) == 2


def test_disable_lidarr_custom_script_turns_off_only_the_managed_notification():
    import json

    from novatag.lidarr_connection import disable_lidarr_custom_script

    calls = []

    class Response:
        def __init__(self, payload):
            self.payload = payload

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def read(self, _limit):
            return json.dumps(self.payload).encode("utf-8")

    def opener(request, timeout):
        calls.append(request)
        if request.full_url.endswith("/notification/12"):
            return Response({"id": 12, "name": "Nova Tag (managed)", "enable": True})
        if request.full_url.endswith("/notification/12?forceSave=true"):
            payload = json.loads(request.data.decode("utf-8"))
            assert payload["enable"] is False
            return Response(payload)
        raise AssertionError(request.full_url)

    connection = LidarrConnection("http://127.0.0.1:8686", "secret", Path("config.xml"))
    message = disable_lidarr_custom_script(connection, 12, opener=opener)

    assert "disabled" in message
    assert len(calls) == 2


def test_lidarr_script_diagnostics_includes_cmd_output_for_space_path_failures():
    import json

    from novatag.lidarr_connection import get_lidarr_script_diagnostics

    class Response:
        def __init__(self, payload):
            self.payload = payload

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def read(self, _limit):
            return json.dumps(self.payload).encode("utf-8")

    def opener(request, timeout):
        if "level=debug" in request.full_url:
            return Response(
                {
                    "records": [
                        {
                            "time": "2026-12-27T22:50:00Z",
                            "level": "Debug",
                            "logger": "cmd.exe",
                            "message": "'<MOCK_INSTALL_DIRECTORY>\\Nova' is not recognized as an internal or external command",
                            "exception": None,
                        }
                    ]
                }
            )
        if "level=error" in request.full_url:
            return Response({"records": []})
        raise AssertionError(request.full_url)

    connection = LidarrConnection("http://127.0.0.1:8686", "secret", Path("config.xml"))
    result = get_lidarr_script_diagnostics(connection, opener=opener)

    assert "not recognized as an internal or external command" in result
