import re
from pathlib import Path


GUI_SOURCE = Path(__file__).resolve().parents[1] / "src" / "novatag" / "gui.py"


def test_lidarr_imports_open_the_visible_processing_view():
    source = GUI_SOURCE.read_text(encoding="utf-8")

    assert 'events.put(("lidarr_import_started", imported_album))' in source
    assert 'elif event[0] == "lidarr_import_started":' in source
    assert "show_view(frame)" in source
    assert "root.lift()" in source
    assert "root.focus_force()" in source
    assert "folder_value.set(str(folder))" in source


def test_lidarr_processing_logs_and_progress_reach_the_processing_window():
    source = GUI_SOURCE.read_text(encoding="utf-8")

    assert 'elif event[0] == "lidarr_import_log":' in source
    assert 'elif event[0] == "lidarr_import_progress":' in source
    assert "append_log(event[1])" in source
    assert "progress_bar.start(12)" in source
    assert 'elif event[0] == "lidarr_import_finished":' in source
    assert "Automatic Lidarr processing completed successfully." in source
    assert "Automatic Lidarr processing failed" in source


def test_manual_and_lidarr_album_jobs_share_one_serial_worker():
    source = GUI_SOURCE.read_text(encoding="utf-8")

    assert 'if running or lidarr_import_worker["active"]:' in source
    assert "not lidarr_auto_approved_folders" in source
    assert "approved = order_approved_imports_fifo(" in source
    assert "if not approved:" in source
    assert "lidarr_auto_approved_folders.intersection_update(" in source
    assert "for imported_album in order_imports_fifo(imports):" in source


def test_recovered_lidarr_imports_require_explicit_user_consent():
    source = GUI_SOURCE.read_text(encoding="utf-8")

    assert 'lidarr_queue_consent = {"prompt_pending": False}' in source
    assert 'elif event[0] == "lidarr_restored_queue_consent_required":' in source
    assert "messagebox.askyesno(" in source
    assert "Resume queued Lidarr albums" in source
    assert "previously deferred album(s) were restored" in source
    assert re.search(
        r'status_value\.set\(\s*"Previously deferred Lidarr albums remain queued\."\s*\)',
        source,
    )


def test_manual_and_automatic_processing_expose_cancellation():
    source = GUI_SOURCE.read_text(encoding="utf-8")

    assert 'text="Cancel processing"' in source
    assert 'cancel_event = active_lidarr_cancel["event"]' in source
    assert "cancel_event.set()" in source
    assert 'elif event[0] == "lidarr_import_cancelled":' in source
    assert 'elif event[0] == "cancelled":' in source
    assert "cancel_event=cancel_event" in source
    assert "cancel_event=manual_cancel_event" in source


def test_cancelled_album_stays_pending_until_explicit_fifo_resume():
    source = GUI_SOURCE.read_text(encoding="utf-8")

    assert "lidarr_pending_imports[folder_key] = imported_album" in source
    assert "lidarr_auto_approved_folders.clear()" in source
    assert "def resume_lidarr_queue() -> None:" in source
    assert "order_imports_fifo(" in source
    assert "tuple(lidarr_pending_imports.values())" in source
    assert "resume_lidarr_button.configure(command=resume_lidarr_queue)" in source


def test_missing_musicbrainz_tags_require_explicit_gui_confirmation():
    source = GUI_SOURCE.read_text(encoding="utf-8")

    assert "def confirm_missing_musicbrainz_dialog(" in source
    assert 'dialog.title("MusicBrainz tags not found")' in source
    assert 'text="Continue"' in source
    assert 'text="Cancel"' in source
    assert "confirm_missing_musicbrainz_fn=confirm_missing_musicbrainz" in source
    assert (
        'events.put(("confirm_missing_musicbrainz", message, ready, result))' in source
    )
    assert 'elif event[0] == "confirm_missing_musicbrainz":' in source


def test_cancelled_lidarr_import_exposes_explicit_resume_control():
    source = GUI_SOURCE.read_text(encoding="utf-8")
    start = source.index('elif event[0] == "lidarr_import_cancelled":')
    end = source.index('elif event[0] == "cancelled":', start)
    handler = source[start:end]

    # Cancellation refreshes the queue view. The worker then emits its idle
    # event, which clears the active flag and refreshes the controls again.
    assert "refresh_pending_lidarr_view()" in handler
    idle_start = source.index('elif event[0] == "lidarr_import_worker_idle":')
    idle_end = source.index('elif event[0] == "lidarr_wake_requested":', idle_start)
    idle_handler = source[idle_start:idle_end]
    assert 'lidarr_import_worker["active"] = False' in idle_handler
    assert "refresh_pending_lidarr_view()" in idle_handler

    refresh_start = source.index("def refresh_pending_lidarr_view() -> None:")
    refresh_end = source.index("def start_lidarr_monitor(", refresh_start)
    refresh_handler = source[refresh_start:refresh_end]
    assert 'state="normal" if can_resume else "disabled"' in refresh_handler
    assert "use Resume queued Lidarr albums when you are ready" in handler


def test_deferred_lidarr_imports_are_listed_on_the_home_screen():
    source = GUI_SOURCE.read_text(encoding="utf-8")

    assert 'text="Pending Lidarr albums"' in source
    assert 'text="Resume pending albums"' in source
    assert "def refresh_pending_lidarr_view() -> None:" in source
    assert "order_imports_fifo(tuple(lidarr_pending_imports.values()))" in source
    assert "pending_lidarr_list.insert(" in source
    assert "pending_resume_button.configure(command=resume_lidarr_queue)" in source


def test_declining_startup_consent_keeps_pending_albums_deferred():
    source = GUI_SOURCE.read_text(encoding="utf-8")
    start = source.index('elif event[0] == "lidarr_import_consent_required":')
    end = source.index('elif event[0] == "lidarr_pending_updated":', start)
    handler = source[start:end]

    assert "lidarr_new_imports_waiting.clear()" in handler
    assert "if answer:" in handler
    assert "lidarr_auto_approved_folders.update(new_keys)" in handler
    assert "refresh_pending_lidarr_view()" in handler
    assert re.search(
        r'status_value\.set\(\s*"New Lidarr album added to the pending queue\."\s*\)',
        handler,
    )
