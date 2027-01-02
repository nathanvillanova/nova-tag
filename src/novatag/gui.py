"""Small standalone album-folder interface for Nova Tag | Enhanced Apple Music Tagging."""

from __future__ import annotations

import logging
import os
import queue
import sys
import threading
from typing import TypedDict

import traceback
from novatag.gui_logging import (
    cleanup_expired_logs,
    default_logs_directory,
    format_log_entry,
)
from pathlib import Path


_CONVERSION_QUALITY_VALUES = ("aac_400", "alac")


def _load_conversion_quality() -> str:
    """Load the saved conversion preference, defaulting to AAC 400 kbps."""
    import json

    from novatag.store.dependencies import app_data_directory

    settings_path = app_data_directory() / "conversion-quality.json"
    try:
        payload = json.loads(settings_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return "aac_400"
    value = payload.get("conversion_quality") if isinstance(payload, dict) else None
    return value if value in _CONVERSION_QUALITY_VALUES else "aac_400"


def _save_conversion_quality(value: str) -> None:
    """Atomically persist the selected conversion preference."""
    import json

    from novatag.store.dependencies import app_data_directory

    if value not in _CONVERSION_QUALITY_VALUES:
        raise ValueError("Unsupported conversion quality.")
    directory = app_data_directory()
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / "conversion-quality.json"
    temporary = directory / "conversion-quality.json.tmp"
    temporary.write_text(
        json.dumps({"conversion_quality": value}, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(target)


class _QueueLogHandler(logging.Handler):
    def __init__(self, events: queue.Queue[tuple]) -> None:
        super().__init__()
        self.events = events

    def emit(self, record: logging.LogRecord) -> None:
        self.events.put(("log", self.format(record)))


def choose_edition_dialog(root, tk, ttk, candidates, format_candidate):
    """Show a scrollable edition picker with permanently visible action buttons."""
    dialog = tk.Toplevel(root)
    single_track_mode = bool(candidates and candidates[0].single_track_match)
    dialog.title(
        "Choose Apple Music recording"
        if single_track_mode
        else "Choose Apple Music edition"
    )
    dialog.configure(background="#202124")
    dialog.transient(root)
    screen_height = dialog.winfo_screenheight()
    screen_width = dialog.winfo_screenwidth()
    width = min(780, max(560, screen_width - 80))
    height = min(620, max(360, screen_height - 100))
    dialog.geometry(f"{width}x{height}")
    dialog.minsize(min(width, 360), min(height, 320))
    dialog.columnconfigure(0, weight=1)
    dialog.rowconfigure(1, weight=1)

    ttk.Label(
        dialog,
        text=(
            "Select the matching Apple Music recording."
            if single_track_mode
            else "Select the matching Apple Music edition, or paste its official URL."
        ),
        wraplength=width - 40,
    ).grid(row=0, column=0, sticky="ew", padx=12, pady=(12, 8))

    list_frame = ttk.Frame(dialog)
    list_frame.grid(row=1, column=0, sticky="nsew", padx=12)
    list_frame.columnconfigure(0, weight=1)
    list_frame.rowconfigure(0, weight=1)
    listing = tk.Listbox(
        list_frame,
        background="#17191c",
        foreground="#e8eaed",
        selectbackground="#365b85",
        selectforeground="#ffffff",
        activestyle="dotbox",
        relief="flat",
        exportselection=False,
    )
    scrollbar = ttk.Scrollbar(list_frame, orient="vertical", command=listing.yview)
    listing.configure(yscrollcommand=scrollbar.set)
    listing.grid(row=0, column=0, sticky="nsew")
    scrollbar.grid(row=0, column=1, sticky="ns")

    for index, item in enumerate(candidates, start=1):
        candidate = item.candidate
        if single_track_mode:
            title = str(candidate.raw.get("trackName", candidate.title))
            artist = str(candidate.raw.get("artistName", candidate.artist))
            listing.insert(
                "end",
                f"{index}. {title} — {artist} | {candidate.title} "
                f"({candidate.country}, {item.score:.1f}/100)",
            )
        else:
            listing.insert(
                "end",
                f"{index}. {candidate.title} — {candidate.artist} "
                f"({candidate.track_count} tracks, {item.score:.1f}/100)",
            )
    if candidates:
        listing.selection_set(0)
        listing.activate(0)

    detail = tk.Text(
        dialog,
        height=5,
        wrap="word",
        background="#17191c",
        foreground="#bdc1c6",
        relief="flat",
        padx=8,
        pady=6,
    )
    detail.grid(row=2, column=0, sticky="ew", padx=12, pady=(8, 6))

    def show_detail(_event=None):
        selection = listing.curselection()
        if not selection:
            return
        detail.configure(state="normal")
        detail.delete("1.0", "end")
        detail.insert(
            "end", format_candidate(candidates[selection[0]], selection[0] + 1)
        )
        detail.configure(state="disabled")

    listing.bind("<<ListboxSelect>>", show_detail)
    show_detail()

    url_value = tk.StringVar()
    url_row = ttk.Frame(dialog)
    url_row.grid(row=3, column=0, sticky="ew", padx=12, pady=(0, 8))
    ttk.Label(url_row, text="Apple Music URL:").pack(side="left")
    ttk.Entry(url_row, textvariable=url_value).pack(
        side="left", fill="x", expand=True, padx=(8, 0)
    )
    if single_track_mode:
        url_row.grid_remove()

    result = {"choice": None}

    def choose_selected(_event=None):
        selection = listing.curselection()
        if selection:
            result["choice"] = selection[0] + 1
            dialog.destroy()

    def choose_url():
        value = url_value.get().strip()
        if value:
            result["choice"] = value
            dialog.destroy()

    def cancel():
        dialog.destroy()

    buttons = ttk.Frame(dialog)
    buttons.grid(
        row=3 if single_track_mode else 4,
        column=0,
        sticky="ew",
        padx=12,
        pady=(0, 12),
    )
    ttk.Button(buttons, text="Cancel", command=cancel).pack(side="right")
    if not single_track_mode:
        ttk.Button(buttons, text="Use Apple Music URL", command=choose_url).pack(
            side="right", padx=(0, 8)
        )
    ttk.Button(
        buttons,
        text="Select recording" if single_track_mode else "Select edition",
        command=choose_selected,
    ).pack(side="right", padx=(0, 8))
    listing.bind("<Double-Button-1>", choose_selected)
    dialog.protocol("WM_DELETE_WINDOW", cancel)
    dialog.grab_set()
    dialog.focus_set()
    root.wait_window(dialog)
    return result["choice"]


def confirm_missing_musicbrainz_dialog(root, tk, ttk, message: str) -> bool:
    """Ask before processing an album that has no detected MusicBrainz tags."""
    dialog = tk.Toplevel(root)
    dialog.title("MusicBrainz tags not found")
    dialog.transient(root)
    dialog.resizable(False, False)
    dialog.columnconfigure(0, weight=1)
    result = {"continue": False}

    ttk.Label(
        dialog,
        text=message,
        wraplength=420,
        justify="left",
    ).grid(row=0, column=0, sticky="ew", padx=20, pady=(20, 16))

    buttons = ttk.Frame(dialog)
    buttons.grid(row=1, column=0, sticky="e", padx=20, pady=(0, 16))

    def continue_processing():
        result["continue"] = True
        dialog.destroy()

    def cancel_processing():
        dialog.destroy()

    ttk.Button(buttons, text="Cancel", command=cancel_processing).pack(side="right")
    ttk.Button(buttons, text="Continue", command=continue_processing).pack(
        side="right", padx=(0, 8)
    )
    dialog.protocol("WM_DELETE_WINDOW", cancel_processing)
    dialog.grab_set()
    dialog.focus_set()
    dialog.update_idletasks()
    width = max(460, dialog.winfo_reqwidth())
    height = dialog.winfo_reqheight()
    x = max(0, (dialog.winfo_screenwidth() - width) // 2)
    y = max(0, (dialog.winfo_screenheight() - height) // 2)
    dialog.geometry(f"{width}x{height}+{x}+{y}")
    root.wait_window(dialog)
    return result["continue"]


def main(*, wake_on_start: bool = False) -> None:
    """Open the GUI and run the same album-finalization engine as Lidarr."""
    from novatag.gui_runtime import (
        configure_portable_data_directory,
        configure_tcl_tk_environment,
        ensure_portable_lidarr_script,
    )

    portable_data_directory = configure_portable_data_directory()
    configure_tcl_tk_environment()
    if getattr(sys, "frozen", False):
        if portable_data_directory is None:
            raise RuntimeError(
                "Nova Tag could not prepare its portable data directory."
            )
        lidarr_resource_directory = Path(
            getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent)
        )
        ensure_portable_lidarr_script(
            data_directory=portable_data_directory,
            resource_directory=lidarr_resource_directory,
        )
    try:
        logs_directory = default_logs_directory()
        expired_log_count = cleanup_expired_logs(logs_directory)
        log_cleanup_error = None
    except OSError as error:
        expired_log_count = 0
        log_cleanup_error = str(error)

    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    import mutagen

    from novatag.command_result import CommandResult
    from novatag.commands.review import format_candidate, review_album
    from novatag.file_types import file_types
    from novatag.store.album_search import CandidateScore
    from novatag.store.processing_state import ProcessingStateStore
    from novatag.lidarr_connection import (
        LidarrConnection,
        discover_lidarr,
        check_lidarr_connection,
        ensure_lidarr_custom_script,
        test_lidarr_custom_script,
        get_lidarr_script_diagnostics,
        disable_lidarr_custom_script,
        remove_lidarr_custom_script,
    )
    from novatag.lidarr_monitor import (
        LidarrAlbumImport,
        LidarrHistoryMonitor,
        LidarrPendingQueueStore,
        order_imports_fifo,
        order_approved_imports_fifo,
        should_auto_process_lidarr_import,
    )
    from novatag.lidarr_scheduler import (
        default_lidarr_script_path,
        prepare_lidarr_custom_script,
        install_lidarr_wake_task,
        remove_lidarr_wake_task,
    )
    from novatag.single_instance import WindowsSingleInstance
    from novatag.lidarr_integration import process_imported_album

    single_instance = WindowsSingleInstance.acquire()
    if single_instance is None:
        return
    single_instance_stop = threading.Event()

    root = tk.Tk()
    root.title("Nova Tag | Enhanced Apple Music Tagging")
    root.geometry("860x720")
    root.minsize(720, 560)
    root.configure(background="#202124")
    style = ttk.Style(root)
    if "clam" in style.theme_names():
        style.theme_use("clam")
    style.configure("TFrame", background="#202124")
    style.configure("TLabel", background="#202124", foreground="#e8eaed")
    style.configure(
        "Pending.TLabelframe",
        background="#202124",
        bordercolor="#5f6368",
        relief="solid",
    )
    style.configure(
        "Pending.TLabelframe.Label",
        background="#202124",
        foreground="#e8eaed",
    )
    style.configure(
        "Pending.TLabel",
        background="#292b2f",
        foreground="#e8eaed",
        padding=(2, 2),
    )
    style.configure("Pending.TFrame", background="#292b2f")
    style.configure(
        "TButton",
        background="#35383d",
        foreground="#f1f3f4",
        bordercolor="#5f6368",
        padding=(9, 5),
    )
    style.map(
        "TButton",
        background=[("active", "#45494f"), ("disabled", "#292b2f")],
        foreground=[("disabled", "#8a8d91")],
    )
    style.configure(
        "TEntry",
        fieldbackground="#292b2f",
        foreground="#f1f3f4",
        insertcolor="#f1f3f4",
        bordercolor="#5f6368",
    )
    style.configure(
        "Vertical.TScrollbar",
        background="#35383d",
        troughcolor="#202124",
        bordercolor="#202124",
        arrowcolor="#e8eaed",
    )
    folder_value = tk.StringVar()
    conversion_quality_value = tk.StringVar(
        value="AAC M4A 400 kbps"
        if _load_conversion_quality() == "aac_400"
        else "ALAC M4A"
    )
    status_value = tk.StringVar(value="Choose a folder containing one album.")
    events: queue.Queue[tuple] = queue.Queue()
    single_instance.start_listener(
        lambda: events.put(("lidarr_wake_requested",)),
        single_instance_stop,
    )
    gui_log_handler = _QueueLogHandler(events)
    gui_log_handler.setFormatter(logging.Formatter("%(levelname)s: %(message)s"))
    root_logger = logging.getLogger()
    root_logger.addHandler(gui_log_handler)
    root_logger.setLevel(logging.INFO)
    mp4_writer_module = sys.modules.get("novatag.file_types.mp4.update")
    mp4_handler = file_types.get("m4a")
    mp4_handler_module = (
        sys.modules.get(mp4_handler.__module__) if mp4_handler is not None else None
    )
    logging.info(
        "Runtime identity: Python %s; executable=%s; GUI module=%s; "
        "review module=%s; MP4 writer module=%s; MP4 handler=%s; "
        "handler module=%s; Mutagen version=%s; Mutagen module=%s",
        sys.version.split()[0],
        sys.executable,
        Path(__file__).resolve(),
        Path(review_album.__code__.co_filename).resolve(),
        getattr(mp4_writer_module, "__file__", "(not loaded)"),
        (
            f"{mp4_handler.__module__}.{getattr(mp4_handler, '__qualname__', '(unknown)')}"
            if mp4_handler is not None
            else "(not registered)"
        ),
        getattr(mp4_handler_module, "__file__", "(not loaded)"),
        getattr(mutagen, "__version__", "(unknown)"),
        getattr(mutagen, "__file__", "(unknown)"),
    )
    running = False

    frame = ttk.Frame(root, padding=12)
    navigation = ttk.Frame(frame)
    navigation.pack(fill="x", pady=(0, 12))
    ttk.Button(navigation, text="Home", command=lambda: show_view(home_frame)).pack(
        side="left"
    )
    ttk.Button(
        navigation,
        text="Lidarr integration",
        command=lambda: (show_view(lidarr_view), refresh_lidarr()),
    ).pack(side="left", padx=(8, 0))
    ttk.Label(frame, text="Album folder or individual audio file").pack(anchor="w")
    folder_row = ttk.Frame(frame)
    folder_row.pack(fill="x", pady=(4, 10))
    ttk.Entry(folder_row, textvariable=folder_value).pack(
        side="left", fill="x", expand=True
    )

    def browse() -> None:
        chosen = filedialog.askdirectory(title="Select an album folder")
        if chosen:
            folder_value.set(chosen)

    browse_button = ttk.Button(folder_row, text="Browse folder…", command=browse)
    browse_button.pack(side="left", padx=(8, 0))

    def browse_track() -> None:
        chosen = filedialog.askopenfilename(
            title="Select an individual audio track",
            filetypes=(("Supported audio", "*.mp3 *.m4a *.flac"), ("All files", "*.*")),
        )
        if chosen:
            folder_value.set(chosen)

    track_browse_button = ttk.Button(
        folder_row, text="Browse track…", command=browse_track
    )
    track_browse_button.pack(side="left", padx=(8, 0))
    quality_row = ttk.Frame(frame)
    quality_row.pack(fill="x", pady=(0, 8))
    ttk.Label(quality_row, text="Conversion Quality").pack(side="left")
    quality_selector = ttk.Combobox(
        quality_row,
        textvariable=conversion_quality_value,
        values=("AAC M4A 400 kbps", "ALAC M4A"),
        state="readonly",
        width=22,
    )
    quality_selector.pack(side="left", padx=(10, 0))
    log_frame = ttk.Frame(frame)
    log_frame.pack(fill="both", expand=True)
    log = tk.Text(
        log_frame,
        wrap="word",
        state="disabled",
        height=22,
        background="#17191c",
        foreground="#e8eaed",
        insertbackground="#e8eaed",
        selectbackground="#3c526f",
        relief="flat",
        padx=8,
        pady=8,
    )
    log.pack(side="left", fill="both", expand=True)
    scrollbar = ttk.Scrollbar(log_frame, orient="vertical", command=log.yview)
    log.configure(yscrollcommand=scrollbar.set)
    scrollbar.pack(side="right", fill="y")

    def append_log(message: str) -> None:
        log.configure(state="normal")
        log.insert("end", format_log_entry(message) + "\n")
        log.see("end")
        log.configure(state="disabled")

    def copy_log() -> None:
        append_log("Manual album log copied to the clipboard.")
        content = log.get("1.0", "end-1c")
        try:
            root.clipboard_clear()
            root.clipboard_append(content)
            root.update_idletasks()
            status_value.set("Manual album log copied to the clipboard.")
        except Exception as error:
            status_value.set("Could not copy the log. See the log for details.")
            append_log(f"Clipboard copy failed: {error}")

    def save_conversion_quality(_event=None) -> None:
        selected = "aac_400" if quality_selector.current() == 0 else "alac"
        try:
            _save_conversion_quality(selected)
        except OSError as error:
            append_log(f"Could not save conversion quality preference: {error}")
            status_value.set("Could not save conversion quality preference.")
        else:
            append_log(
                "Conversion Quality saved: "
                + ("AAC M4A 400 kbps." if selected == "aac_400" else "ALAC M4A.")
            )

    quality_selector.bind("<<ComboboxSelected>>", save_conversion_quality)

    controls = ttk.Frame(frame)
    controls.pack(fill="x", pady=(10, 0))
    preview_button = ttk.Button(controls, text="Preview only")
    preview_button.pack(side="left")
    process_button = ttk.Button(controls, text="Process selection")
    process_button.pack(side="left", padx=(8, 0))

    def request_processing_cancel() -> None:
        cancel_event = active_lidarr_cancel["event"]
        if cancel_event is None or cancel_event.is_set():
            return
        cancel_event.set()
        cancel_button.configure(state="disabled")
        status_value.set(
            "Cancellation requested; waiting for the current operation to stop…"
        )
        append_log("Cancellation requested by the user.")

    cancel_button = ttk.Button(
        controls,
        text="Cancel processing",
        state="disabled",
        command=request_processing_cancel,
    )
    cancel_button.pack(side="left", padx=(8, 0))
    resume_lidarr_button = ttk.Button(
        controls, text="Resume queued Lidarr albums", state="disabled"
    )
    resume_lidarr_button.pack(side="left", padx=(8, 0))
    ttk.Button(controls, text="Copy log", command=copy_log).pack(
        side="left", padx=(8, 0)
    )
    ttk.Label(controls, textvariable=status_value).pack(side="left", padx=(12, 0))
    progress_bar = ttk.Progressbar(
        controls, mode="indeterminate", length=150, maximum=100
    )

    def select_edition(candidates: list[CandidateScore]) -> int | str | None:
        ready = threading.Event()
        result: dict[str, int | str | None] = {"choice": None}
        events.put(("choose", candidates, ready, result))
        ready.wait()
        return result["choice"]

    def confirm_missing_musicbrainz(message: str) -> bool:
        ready = threading.Event()
        result = {"continue": False}
        events.put(("confirm_missing_musicbrainz", message, ready, result))
        ready.wait()
        return result["continue"]

    def start(*, preview_only: bool) -> None:
        nonlocal running
        text = folder_value.get().strip()
        if not text:
            messagebox.showwarning(
                "Selection required",
                "Choose an album folder or individual audio file first.",
            )
            return
        folder = Path(text)
        supported_track = folder.is_file() and folder.suffix.casefold() in {
            ".mp3",
            ".m4a",
            ".flac",
        }
        if not folder.is_dir() and not supported_track:
            messagebox.showerror(
                "Invalid selection",
                "Choose an existing album folder or an MP3, M4A or FLAC file.",
            )
            return
        if running or lidarr_import_worker["active"]:
            status_value.set(
                "Another album is already being processed. It will run next in the Lidarr queue."
            )
            return
        running = True
        manual_cancel_event = threading.Event()
        active_lidarr_cancel["event"] = manual_cancel_event
        cancel_button.configure(state="normal")
        preview_button.configure(state="disabled")
        process_button.configure(state="disabled")
        browse_button.configure(state="disabled")
        item_label = "track" if supported_track else "album"
        status_value.set(
            "Preparing read-only preview…"
            if preview_only
            else f"Processing {item_label}…"
        )
        label = "Preview" if preview_only else "Processing"
        selected_conversion_quality = (
            "aac_400"
            if conversion_quality_value.get() == "AAC M4A 400 kbps"
            else "alac"
        )
        append_log(f"\n--- {label} {item_label}: {folder} ---")

        def worker() -> None:
            try:
                _selected, result = review_album(
                    folder,
                    interactive=True,
                    state_store=None if preview_only else ProcessingStateStore(),
                    force=not preview_only,
                    preview_only=preview_only,
                    output_fn=lambda line: events.put(("log", line)),
                    select_candidate_fn=select_edition,
                    progress_fn=lambda message: events.put(("progress", message)),
                    cancel_event=manual_cancel_event,
                    conversion_quality=selected_conversion_quality,
                )
                events.put(("finished", result, None, preview_only))
            except InterruptedError as error:
                events.put(("cancelled", str(error), preview_only))
            except Exception as error:
                events.put(("log", traceback.format_exc()))
                events.put(("finished", CommandResult.FAIL, error, preview_only))

        threading.Thread(target=worker, daemon=True).start()

    def resume_lidarr_queue() -> None:
        # Rebuild from the pending album records so a cancelled job is resumed
        # explicitly and FIFO order remains based on the original import times.
        while True:
            try:
                lidarr_pending_queue.get_nowait()
            except queue.Empty:
                break
        for imported_album in order_imports_fifo(
            tuple(lidarr_pending_imports.values())
        ):
            folder_key = str(imported_album.track_paths[0].parent.resolve()).casefold()
            lidarr_pending_queue.put(folder_key)
        lidarr_auto_approved_folders.clear()
        lidarr_new_imports_waiting.clear()
        # Resume approves only the jobs currently in the deferred queue.
        # It does not grant blanket consent for imports arriving later.
        lidarr_auto_approved_folders.update(lidarr_pending_imports)
        refresh_pending_lidarr_view()
        start_lidarr_import_worker()

    resume_lidarr_button.configure(command=resume_lidarr_queue)

    preview_button.configure(command=lambda: start(preview_only=True))
    process_button.configure(command=lambda: start(preview_only=False))

    # The home screen makes the two supported operating modes explicit.
    home_frame = ttk.Frame(root, padding=28)
    ttk.Label(
        home_frame,
        text="Nova Tag | Enhanced Apple Music Tagging",
        font=("Segoe UI", 22, "bold"),
    ).pack(anchor="w")
    ttk.Label(
        home_frame,
        text="Choose how you want to use Nova Tag.",
        font=("Segoe UI", 11),
    ).pack(anchor="w", pady=(4, 24))
    ttk.Button(
        home_frame,
        text="Manual tagging",
        command=lambda: show_view(frame),
    ).pack(fill="x", ipady=14, pady=(0, 12))
    ttk.Button(
        home_frame,
        text="Lidarr integration",
        command=lambda: (show_view(lidarr_view), refresh_lidarr()),
    ).pack(fill="x", ipady=14)
    ttk.Label(
        home_frame,
        text="Tag an album folder or an individual track, or connect Lidarr for post-import automation.",
        wraplength=560,
    ).pack(anchor="w", pady=(18, 0))

    pending_lidarr_frame = ttk.LabelFrame(
        home_frame,
        text="Pending Lidarr albums",
        padding=10,
        style="Pending.TLabelframe",
    )
    pending_lidarr_frame.pack(fill="x", pady=(18, 0))
    pending_lidarr_panel = ttk.Frame(
        pending_lidarr_frame, style="Pending.TFrame", padding=2
    )
    pending_lidarr_panel.pack(fill="x")
    pending_lidarr_status = tk.StringVar(value="No pending Lidarr albums.")
    ttk.Label(
        pending_lidarr_panel,
        textvariable=pending_lidarr_status,
        wraplength=560,
        style="Pending.TLabel",
    ).pack(anchor="w", pady=(0, 6))
    pending_lidarr_list = tk.Listbox(
        pending_lidarr_panel,
        height=4,
        background="#17191c",
        foreground="#e8eaed",
        selectbackground="#365b85",
        selectforeground="#ffffff",
        highlightbackground="#5f6368",
        highlightcolor="#8ab4f8",
        highlightthickness=1,
        relief="flat",
        activestyle="none",
        borderwidth=0,
    )
    pending_lidarr_list.pack(fill="x")
    pending_resume_button = ttk.Button(
        pending_lidarr_panel,
        text="Resume pending albums",
        state="disabled",
    )
    pending_resume_button.pack(anchor="e", pady=(8, 0))
    pending_resume_button.configure(command=resume_lidarr_queue)

    # Keep the entire Lidarr page reachable on shorter windows and smaller displays.
    # The log can grow, but it must never push the script path or setup guidance off-screen.
    lidarr_view = ttk.Frame(root)
    lidarr_canvas = tk.Canvas(
        lidarr_view,
        background="#202124",
        highlightthickness=0,
        borderwidth=0,
    )
    lidarr_scrollbar = ttk.Scrollbar(
        lidarr_view, orient="vertical", command=lidarr_canvas.yview
    )
    lidarr_canvas.configure(yscrollcommand=lidarr_scrollbar.set)
    lidarr_canvas.pack(side="left", fill="both", expand=True)
    lidarr_scrollbar.pack(side="right", fill="y")
    lidarr_frame = ttk.Frame(lidarr_canvas, padding=18)
    lidarr_canvas_window = lidarr_canvas.create_window(
        (0, 0), window=lidarr_frame, anchor="nw"
    )
    lidarr_frame.bind(
        "<Configure>",
        lambda _event: lidarr_canvas.configure(scrollregion=lidarr_canvas.bbox("all")),
    )
    lidarr_canvas.bind(
        "<Configure>",
        lambda event: lidarr_canvas.itemconfigure(
            lidarr_canvas_window, width=event.width
        ),
    )
    lidarr_canvas.bind(
        "<MouseWheel>",
        lambda event: lidarr_canvas.yview_scroll(int(-event.delta / 120), "units"),
    )
    lidarr_navigation = ttk.Frame(lidarr_frame)
    lidarr_navigation.pack(fill="x", pady=(0, 10))
    ttk.Button(
        lidarr_navigation,
        text="← Home",
        command=lambda: show_view(home_frame),
    ).pack(side="left")
    ttk.Label(
        lidarr_frame, text="Lidarr integration", font=("Segoe UI", 18, "bold")
    ).pack(anchor="w")
    ttk.Label(
        lidarr_frame,
        text="Nova Tag can look for a local Lidarr installation and test its API connection.",
        wraplength=650,
    ).pack(anchor="w", pady=(8, 12))
    lidarr_status = tk.StringVar(value="Not checked yet.")
    lidarr_address = tk.StringVar(value="No Lidarr instance detected.")
    lidarr_version = tk.StringVar(value="")
    ttk.Label(lidarr_frame, text="Discovery").pack(anchor="w")
    ttk.Label(lidarr_frame, textvariable=lidarr_address, wraplength=650).pack(
        anchor="w", pady=(4, 8)
    )
    ttk.Label(lidarr_frame, text="Connection test").pack(anchor="w")
    ttk.Label(lidarr_frame, textvariable=lidarr_status, wraplength=650).pack(
        anchor="w", pady=(4, 2)
    )
    ttk.Label(lidarr_frame, textvariable=lidarr_version).pack(anchor="w", pady=(0, 4))
    lidarr_source_script_path = (
        portable_data_directory / "Lidarr Custom Script.bat"
        if portable_data_directory is not None
        else Path(__file__).resolve().parents[2] / "Lidarr Custom Script.bat"
    )
    lidarr_script_path = default_lidarr_script_path()
    lidarr_primary_actions = ttk.Frame(lidarr_frame)
    lidarr_primary_actions.pack(fill="x", pady=(2, 8))
    lidarr_test_button = ttk.Button(lidarr_primary_actions, text="Test connection")
    lidarr_test_button.pack(side="left")
    lidarr_setup_button = ttk.Button(
        lidarr_primary_actions,
        text="Install and test integration",
        state="disabled",
        command=lambda: start_lidarr_setup(),
    )
    lidarr_setup_button.pack(side="left", padx=(8, 0))
    lidarr_remove_button = ttk.Button(
        lidarr_primary_actions,
        text="Remove integration",
        state="disabled",
        command=lambda: start_lidarr_removal(),
    )
    lidarr_remove_button.pack(side="left", padx=(8, 0))
    ttk.Button(
        lidarr_primary_actions,
        text="Detect Lidarr again",
        command=lambda: refresh_lidarr(),
    ).pack(side="left", padx=(8, 0))
    ttk.Label(lidarr_frame, text="Connection and integration log").pack(
        anchor="w", pady=(4, 4)
    )
    lidarr_log_frame = ttk.Frame(lidarr_frame)
    lidarr_log_frame.pack(fill="both", expand=True, pady=(0, 8))
    lidarr_log = tk.Text(
        lidarr_log_frame,
        wrap="word",
        state="disabled",
        height=12,
        background="#17191c",
        foreground="#e8eaed",
        insertbackground="#e8eaed",
        selectbackground="#3c526f",
        relief="flat",
        padx=8,
        pady=8,
    )
    lidarr_log.pack(side="left", fill="both", expand=True)
    lidarr_log_scrollbar = ttk.Scrollbar(
        lidarr_log_frame, orient="vertical", command=lidarr_log.yview
    )
    lidarr_log.configure(yscrollcommand=lidarr_log_scrollbar.set)
    lidarr_log_scrollbar.pack(side="right", fill="y")

    def append_lidarr_log(message: str) -> None:
        lidarr_log.configure(state="normal")
        lidarr_log.insert("end", format_log_entry(message) + chr(10))
        lidarr_log.see("end")
        lidarr_log.configure(state="disabled")

    def copy_lidarr_log() -> None:
        append_lidarr_log("Lidarr integration log copied to the clipboard.")
        content = lidarr_log.get("1.0", "end-1c")
        try:
            root.clipboard_clear()
            root.clipboard_append(content)
            root.update_idletasks()
            lidarr_status.set("Lidarr log copied to the clipboard.")
        except Exception as error:
            lidarr_status.set("Could not copy the Lidarr log. See the log for details.")
            append_lidarr_log(f"Clipboard copy failed: {error}")

    append_lidarr_log(
        "Lidarr integration diagnostics opened. API keys and other secrets are never written to this log."
    )
    append_lidarr_log(
        "Lidarr Custom Script stdout and stderr are retrieved from Lidarr's Debug and Error logs; Nova Tag does not create separate integration log files."
    )
    append_lidarr_log(
        "Lidarr records script stdout at Debug and stderr at Error; set Lidarr's General > Log Level to Debug to capture normal wake confirmations."
    )
    if expired_log_count:
        append_lidarr_log(
            f"Removed {expired_log_count} diagnostic backup log(s) older than 30 days."
        )
    if log_cleanup_error:
        append_lidarr_log(f"Could not complete 30-day log cleanup: {log_cleanup_error}")

    lidarr_log_actions = ttk.Frame(lidarr_frame)
    lidarr_log_actions.pack(fill="x", pady=(0, 8))
    ttk.Button(lidarr_log_actions, text="Copy log", command=copy_lidarr_log).pack(
        side="left"
    )

    class ActiveLidarrState(TypedDict):
        connection: LidarrConnection | None
        connected: bool
        notification_id: int | None

    active_lidarr: ActiveLidarrState = {
        "connection": None,
        "connected": False,
        "notification_id": None,
    }
    lidarr_monitor_runtime = {
        "monitor": None,
        "stop": None,
        "wake": None,
        "ready": None,
    }
    lidarr_pending_queue: queue.Queue = queue.Queue()
    lidarr_pending_imports: dict[str, LidarrAlbumImport] = {}
    lidarr_pending_store = LidarrPendingQueueStore()
    lidarr_active_folders: set[str] = set()
    lidarr_import_worker = {"active": False}
    # Fresh imports have separate, per-album consent so they can never
    # accidentally release older deferred jobs.
    lidarr_queue_consent = {"prompt_pending": False}
    lidarr_auto_approved_folders: set[str] = set()
    lidarr_new_imports_waiting: set[str] = set()
    lidarr_wake_startup_pending = bool(wake_on_start)
    lidarr_cancelled_event_ids: set[int] = set()
    active_lidarr_cancel = {"event": None}

    # Deferred jobs survive a normal close/restart. They remain idle until the
    # user explicitly accepts the startup prompt or presses Resume.
    for restored_import in lidarr_pending_store.load():
        restored_key = str(restored_import.track_paths[0].parent.resolve()).casefold()
        lidarr_pending_imports[restored_key] = restored_import
        lidarr_pending_queue.put(restored_key)

    def save_pending_lidarr_queue() -> None:
        try:
            lidarr_pending_store.save(tuple(lidarr_pending_imports.values()))
        except OSError as error:
            events.put(
                (
                    "lidarr_import_log",
                    f"WARNING: Could not persist the deferred Lidarr queue: {error}",
                )
            )

    def refresh_pending_lidarr_view() -> None:
        pending_lidarr_list.delete(0, "end")
        pending = order_imports_fifo(tuple(lidarr_pending_imports.values()))
        for imported_album in pending:
            if not imported_album.track_paths:
                continue
            album_folder = imported_album.track_paths[0].parent
            pending_lidarr_list.insert(
                "end",
                f"{album_folder.parent.name} — {album_folder.name} "
                f"(Lidarr album {imported_album.album_id})",
            )
        count = len(pending)
        if count:
            if lidarr_auto_approved_folders:
                pending_lidarr_status.set(
                    f"{len(lidarr_auto_approved_folders)} new album(s) approved for processing; "
                    "previously deferred albums remain queued."
                )
            else:
                pending_lidarr_status.set(
                    f"{count} album(s) are waiting. Nothing will start until you choose Resume."
                )
        else:
            pending_lidarr_status.set("No pending Lidarr albums.")
        can_resume = (
            count > 0
            and not lidarr_auto_approved_folders
            and not lidarr_import_worker["active"]
        )
        pending_resume_button.configure(state="normal" if can_resume else "disabled")
        resume_lidarr_button.configure(state="normal" if can_resume else "disabled")

    def start_lidarr_monitor(connection) -> None:
        current = lidarr_monitor_runtime.get("monitor")
        if current is not None and current.connection == connection:
            return
        old_stop = lidarr_monitor_runtime.get("stop")
        if old_stop is not None:
            old_stop.set()
        monitor = LidarrHistoryMonitor(connection)
        stop_event = threading.Event()
        wake_event = threading.Event()
        ready_event = threading.Event()
        lidarr_monitor_runtime.update(
            {
                "monitor": monitor,
                "stop": stop_event,
                "wake": wake_event,
                "ready": ready_event,
            }
        )
        append_lidarr_log(
            "Direct Lidarr API monitoring is active. Nova Tag checks successful import history and Lidarr Custom Script Debug/Error logs every 30 seconds."
        )

        def monitor_worker() -> None:
            first_poll = True
            last_error = None
            last_log_error = None
            known_log_lines: set[str] = set()
            first_log_poll = True
            while not stop_event.is_set():
                try:
                    result = monitor.poll()
                except Exception as error:
                    message = f"{type(error).__name__}: {error}"
                    if message != last_error:
                        events.put(("lidarr_monitor_error", message))
                    last_error = message
                else:
                    if last_error is not None:
                        events.put(("lidarr_monitor_recovered",))
                    last_error = None
                    if result.imports:
                        events.put(("lidarr_imports", result.imports, first_poll))
                    if first_poll:
                        events.put(("lidarr_initial_poll_complete",))
                        first_poll = False
                try:
                    diagnostics = get_lidarr_script_diagnostics(connection)
                except Exception as error:
                    message = f"{type(error).__name__}: {error}"
                    if message != last_log_error:
                        events.put(("lidarr_log_monitor_error", message))
                    last_log_error = message
                    if first_log_poll:
                        first_log_poll = False
                        ready_event.set()
                else:
                    if last_log_error is not None:
                        events.put(("lidarr_log_monitor_recovered",))
                    last_log_error = None
                    if "no Custom Script process details" not in diagnostics:
                        lines = [
                            line for line in diagnostics.splitlines() if line.strip()
                        ]
                        if first_log_poll:
                            known_log_lines.update(lines)
                            first_log_poll = False
                        else:
                            for line in lines:
                                if line not in known_log_lines:
                                    known_log_lines.add(line)
                                    events.put(("lidarr_remote_log", line))
                    else:
                        first_log_poll = False
                    if not ready_event.is_set():
                        ready_event.set()
                wake_event.wait(30)
                wake_event.clear()

        threading.Thread(
            target=monitor_worker,
            name="NovaTagLidarrHistoryMonitor",
            daemon=True,
        ).start()

    def start_lidarr_import_worker() -> None:
        if (
            not lidarr_auto_approved_folders
            or running
            or lidarr_import_worker["active"]
            or not lidarr_pending_imports
        ):
            return
        lidarr_import_worker["active"] = True
        selected_conversion_quality = (
            "aac_400"
            if conversion_quality_value.get() == "AAC M4A 400 kbps"
            else "alac"
        )

        def worker() -> None:
            while True:
                # Process only album folders explicitly approved for this run.
                # This keeps old deferred jobs separate from newly approved imports.
                approved = order_approved_imports_fifo(
                    lidarr_pending_imports, lidarr_auto_approved_folders
                )
                if not approved:
                    lidarr_auto_approved_folders.intersection_update(
                        lidarr_pending_imports
                    )
                    events.put(("lidarr_import_worker_idle",))
                    return
                imported_album = approved[0]
                folder_key = str(
                    imported_album.track_paths[0].parent.resolve()
                ).casefold()
                lidarr_auto_approved_folders.discard(folder_key)
                imported_album = lidarr_pending_imports.pop(folder_key, None)
                if imported_album is None:
                    continue
                save_pending_lidarr_queue()
                events.put(("lidarr_pending_updated",))
                lidarr_active_folders.add(folder_key)
                cancel_event = threading.Event()
                active_lidarr_cancel["event"] = cancel_event
                events.put(("lidarr_import_started", imported_album))
                monitor = lidarr_monitor_runtime.get("monitor")
                skip_quiet_period = (
                    monitor.is_import_ready(imported_album)
                    if monitor is not None
                    else False
                )
                try:
                    result = process_imported_album(
                        imported_album.track_paths,
                        interactive=True,
                        select_candidate_fn=select_edition,
                        output_fn=lambda line: events.put(("lidarr_import_log", line)),
                        progress_fn=lambda line: events.put(
                            ("lidarr_import_progress", line)
                        ),
                        cancel_event=cancel_event,
                        skip_quiet_period=skip_quiet_period,
                        ready_callback=(
                            lambda current_monitor=monitor, current_album=imported_album: (
                                current_monitor.mark_import_ready(current_album)
                                if current_monitor is not None
                                else None
                            )
                        ),
                        confirm_missing_musicbrainz_fn=confirm_missing_musicbrainz,
                        conversion_quality=selected_conversion_quality,
                    )
                    if monitor is not None:
                        # A processing failure is terminal for this import event.
                        # Releasing it for the next history poll caused an endless
                        # retry loop and repeated the three-second readiness gate.
                        monitor.acknowledge_import(imported_album)
                except InterruptedError as error:
                    monitor = lidarr_monitor_runtime.get("monitor")
                    lidarr_cancelled_event_ids.update(imported_album.event_ids)
                    lidarr_pending_imports[folder_key] = imported_album
                    save_pending_lidarr_queue()
                    lidarr_auto_approved_folders.clear()
                    if monitor is not None:
                        monitor.retry_import(imported_album)
                    events.put(("lidarr_import_cancelled", imported_album, str(error)))
                except Exception:
                    error_text = traceback.format_exc()
                    monitor = lidarr_monitor_runtime.get("monitor")
                    if monitor is not None:
                        try:
                            # Unexpected processing errors are terminal too. The
                            # diagnostic traceback is shown below; never auto-retry.
                            monitor.acknowledge_import(imported_album)
                        except Exception as acknowledge_error:
                            events.put(
                                (
                                    "lidarr_import_log",
                                    f"Could not record the failed import outcome: {acknowledge_error}",
                                )
                            )
                    events.put(
                        (
                            "lidarr_import_finished",
                            imported_album,
                            None,
                            error_text,
                        )
                    )
                else:
                    events.put(("lidarr_import_finished", imported_album, result, None))
                finally:
                    active_lidarr_cancel["event"] = None
                    lidarr_active_folders.discard(folder_key)

        threading.Thread(
            target=worker,
            name="NovaTagLidarrAlbumProcessor",
            daemon=True,
        ).start()

    def queue_lidarr_imports(imports, *, auto_process: bool = False) -> None:
        # Lidarr history may return groups in reverse or unspecified order.
        # Only a genuinely new folder is eligible for the new-import consent
        # decision; merging another event into a deferred folder never releases it.
        added = False
        new_folder_keys: set[str] = set()
        for imported_album in order_imports_fifo(imports):
            if set(imported_album.event_ids).issubset(lidarr_cancelled_event_ids):
                continue
            if not imported_album.track_paths:
                continue
            folder_key = str(imported_album.track_paths[0].parent.resolve()).casefold()
            events.put(
                (
                    "lidarr_import_log",
                    f"Detected Lidarr import for album ID {imported_album.album_id}: "
                    f"{len(imported_album.track_paths)} audio file(s) across "
                    f"{len(imported_album.event_ids)} import event(s).",
                )
            )
            existing = lidarr_pending_imports.get(folder_key)
            if existing is None:
                lidarr_pending_imports[folder_key] = imported_album
                lidarr_pending_queue.put(folder_key)
                new_folder_keys.add(folder_key)
                added = True
            else:
                merged_paths = tuple(
                    sorted(
                        set(existing.track_paths) | set(imported_album.track_paths),
                        key=lambda path: str(path).casefold(),
                    )
                )
                merged_ids = tuple(
                    sorted(set(existing.event_ids) | set(imported_album.event_ids))
                )
                latest_date = max(
                    existing.latest_event_date,
                    imported_album.latest_event_date,
                )
                first_date = min(
                    existing.first_event_date or existing.latest_event_date,
                    imported_album.first_event_date or imported_album.latest_event_date,
                )
                lidarr_pending_imports[folder_key] = LidarrAlbumImport(
                    imported_album.album_id,
                    merged_paths,
                    merged_ids,
                    latest_date,
                    first_date,
                )
                added = True
        if added:
            save_pending_lidarr_queue()
            refresh_pending_lidarr_view()
        if new_folder_keys and auto_process:
            lidarr_auto_approved_folders.update(new_folder_keys)
            append_lidarr_log(
                "Nova Tag was launched by Lidarr for a new import; processing that new album automatically."
            )
            refresh_pending_lidarr_view()
            start_lidarr_import_worker()
        elif new_folder_keys:
            lidarr_new_imports_waiting.update(new_folder_keys)
            if not lidarr_queue_consent["prompt_pending"]:
                lidarr_queue_consent["prompt_pending"] = True
                events.put(("lidarr_import_consent_required",))

    def show_view(view) -> None:
        for page in (home_frame, frame, lidarr_view):
            page.pack_forget()
        view.pack(fill="both", expand=True)

    def refresh_lidarr() -> None:
        append_lidarr_log("Starting Lidarr configuration discovery.")
        connection = discover_lidarr()
        active_lidarr["connection"] = connection
        active_lidarr["connected"] = False
        active_lidarr["notification_id"] = None
        lidarr_setup_button.configure(state="disabled")
        lidarr_remove_button.configure(state="disabled")
        lidarr_version.set("")
        if connection is None:
            lidarr_address.set(
                "No standard local Lidarr configuration was found. Make sure Lidarr is installed on this PC."
            )
            lidarr_status.set("Not connected.")
            lidarr_test_button.configure(state="disabled")
            append_lidarr_log(
                "No supported local Lidarr configuration was found. "
                "Checked standard ProgramData and LocalAppData locations. "
                "No API key or connection details were available."
            )
        else:
            lidarr_address.set(
                f"Found configuration: {connection.config_path}\nAddress: {connection.base_url}"
            )
            lidarr_status.set("Configuration found. Ready to test the connection.")
            lidarr_test_button.configure(state="normal")
            append_lidarr_log(f"Configuration found: {connection.config_path}")
            append_lidarr_log(f"Detected Lidarr address: {connection.base_url}")
            append_lidarr_log(
                "API key: loaded from the local configuration file; value is intentionally hidden."
            )

    def start_lidarr_test() -> None:
        connection = active_lidarr["connection"]
        if connection is None:
            refresh_lidarr()
            connection = active_lidarr["connection"]
        if connection is None:
            return
        lidarr_test_button.configure(state="disabled")
        lidarr_status.set("Testing connection…")
        append_lidarr_log("Starting authenticated Lidarr connection test.")
        append_lidarr_log(
            f"Request: GET {connection.base_url.rstrip('/')}/api/v1/system/status"
        )
        append_lidarr_log("Authentication: X-Api-Key header (secret value not logged).")

        def worker() -> None:
            try:
                result = check_lidarr_connection(connection)
            except Exception:
                result = None
                events.put(("lidarr_test_error", traceback.format_exc()))
            else:
                events.put(("lidarr_tested", result))

        threading.Thread(target=worker, daemon=True).start()

    def start_lidarr_removal() -> None:
        connection = active_lidarr["connection"]
        if connection is None or not active_lidarr["connected"]:
            lidarr_status.set(
                "Connect to Lidarr successfully before removing the integration."
            )
            return
        if not messagebox.askyesno(
            "Remove Nova Tag integration",
            "Remove only the 'Nova Tag (managed)' Custom Script connection from Lidarr? "
            "Other Lidarr connections and all music files will be left untouched.",
            parent=root,
        ):
            return
        lidarr_remove_button.configure(state="disabled")
        lidarr_setup_button.configure(state="disabled")
        lidarr_status.set("Removing Nova Tag's managed Lidarr connection…")
        append_lidarr_log(
            "User requested removal of the Nova Tag managed Lidarr connection."
        )

        def worker() -> None:
            try:
                result = remove_lidarr_custom_script(connection)
                events.put(("lidarr_removal_result", result))
                if result.success:
                    try:
                        message = remove_lidarr_wake_task()
                    except Exception as task_error:
                        events.put(("lidarr_wake_task_remove_error", str(task_error)))
                    else:
                        events.put(("lidarr_wake_task_removed", message))
            except Exception:
                events.put(("lidarr_removal_error", traceback.format_exc()))

        threading.Thread(target=worker, daemon=True).start()

    def start_lidarr_setup() -> None:
        connection = active_lidarr["connection"]
        if connection is None or not active_lidarr["connected"]:
            lidarr_status.set(
                "Test the Lidarr connection successfully before installing the integration."
            )
            return
        if not lidarr_source_script_path.is_file():
            lidarr_status.set(
                "The bundled Lidarr integration script could not be found."
            )
            append_lidarr_log(
                f"Integration script source missing: {lidarr_source_script_path}"
            )
            return
        lidarr_setup_button.configure(state="disabled")
        lidarr_status.set(
            "Installing the Nova Tag integration and testing it through Lidarr…"
        )
        append_lidarr_log("Starting managed Custom Script registration.")
        append_lidarr_log(f"Launcher source: {lidarr_source_script_path}")
        append_lidarr_log(f"Service-safe launcher target: {lidarr_script_path}")

        def worker() -> None:
            try:
                monitor_ready = lidarr_monitor_runtime.get("ready")
                if monitor_ready is not None and not monitor_ready.wait(25):
                    events.put(
                        (
                            "lidarr_api_diagnostics",
                            "WARNING: Lidarr log monitoring did not finish its initial baseline before setup; the wake task will still be tested.",
                        )
                    )
                prepared_script = prepare_lidarr_custom_script(
                    lidarr_source_script_path,
                    lidarr_script_path,
                )
                events.put(
                    (
                        "lidarr_script_prepared",
                        "Prepared the Custom Script in a path without spaces and granted Lidarr LocalService read/execute access to that dedicated folder only.",
                    )
                )
                wake_task_message = install_lidarr_wake_task()
                events.put(("lidarr_wake_task", wake_task_message))
                setup = ensure_lidarr_custom_script(connection, prepared_script)
                if not setup.success or setup.notification_id is None:
                    events.put(("lidarr_setup_result", setup, None))
                    return
                events.put(("lidarr_setup_registered", setup))
                success, message = test_lidarr_custom_script(
                    connection, setup.notification_id
                )
                events.put(
                    ("lidarr_setup_tested", setup.notification_id, success, message)
                )
                if not success:
                    try:
                        disabled_message = disable_lidarr_custom_script(
                            connection, setup.notification_id
                        )
                    except Exception as disable_error:
                        events.put(
                            (
                                "lidarr_api_diagnostics",
                                f"WARNING: Could not disable the failed integration automatically: {disable_error}",
                            )
                        )
                    else:
                        events.put(("lidarr_api_diagnostics", disabled_message))
                    try:
                        diagnostics = get_lidarr_script_diagnostics(connection)
                    except Exception as diagnostic_error:
                        events.put(
                            (
                                "lidarr_api_diagnostics",
                                f"Could not retrieve Lidarr's own logs: {diagnostic_error}",
                            )
                        )
                    else:
                        events.put(("lidarr_api_diagnostics", diagnostics))
            except Exception:
                events.put(("lidarr_setup_error", traceback.format_exc()))
                # Initial registration can fail while Lidarr validates the Custom Script.
                # Retrieve its process output here as well as after an explicit Test failure.
                try:
                    diagnostics = get_lidarr_script_diagnostics(connection)
                except Exception as diagnostic_error:
                    events.put(
                        (
                            "lidarr_api_diagnostics",
                            f"Could not retrieve Lidarr's own logs after setup failed: {diagnostic_error}",
                        )
                    )
                else:
                    events.put(("lidarr_api_diagnostics", diagnostics))

        threading.Thread(target=worker, daemon=True).start()

    lidarr_test_button.configure(command=start_lidarr_test)
    show_view(home_frame)
    refresh_pending_lidarr_view()
    if lidarr_pending_imports:
        events.put(
            ("lidarr_restored_queue_consent_required", len(lidarr_pending_imports))
        )

    def poll() -> None:
        nonlocal running, lidarr_wake_startup_pending
        try:
            while True:
                event = events.get_nowait()
                if event[0] == "log":
                    append_log(event[1])
                elif event[0] == "choose":
                    candidates, ready, result = event[1:]
                    result["choice"] = choose_edition_dialog(
                        root, tk, ttk, candidates, format_candidate
                    )
                    ready.set()
                elif event[0] == "confirm_missing_musicbrainz":
                    message, ready, result = event[1:]
                    result["continue"] = confirm_missing_musicbrainz_dialog(
                        root, tk, ttk, message
                    )
                    ready.set()
                elif event[0] == "progress":
                    status_value.set(event[1])
                    append_log(event[1])
                    if not progress_bar.winfo_ismapped():
                        progress_bar.pack(side="right", padx=(8, 0))
                        progress_bar.start(12)
                elif event[0] == "lidarr_tested":
                    result = event[1]
                    lidarr_test_button.configure(state="normal")
                    lidarr_status.set(result.message)
                    append_lidarr_log(
                        f"Connection test result: {'SUCCESS' if result.success else 'FAILED'}."
                    )
                    append_lidarr_log(f"Result: {result.message}")
                    active_lidarr["connected"] = result.success
                    lidarr_setup_button.configure(
                        state="normal"
                        if result.success and lidarr_source_script_path.is_file()
                        else "disabled"
                    )
                    lidarr_remove_button.configure(
                        state="normal" if result.success else "disabled"
                    )
                    if result.success:
                        start_lidarr_monitor(active_lidarr["connection"])
                        details = f"Lidarr version {result.version}"
                        append_lidarr_log(f"Detected Lidarr version: {result.version}")
                        if result.instance_name:
                            details += f" — {result.instance_name}"
                            append_lidarr_log(
                                f"Lidarr instance name: {result.instance_name}"
                            )
                        lidarr_version.set(details)
                    else:
                        lidarr_version.set("")
                    append_lidarr_log("Connection test finished.")
                elif event[0] == "lidarr_test_error":
                    lidarr_test_button.configure(state="normal")
                    lidarr_status.set(
                        "The connection test encountered an unexpected error. See the log."
                    )
                    append_lidarr_log(
                        "Connection test failed with an unexpected exception."
                    )
                    append_lidarr_log(event[1])
                elif (
                    event[0] == "lidarr_script_prepared"
                    or event[0] == "lidarr_wake_task"
                ):
                    append_lidarr_log(event[1])
                elif event[0] == "lidarr_setup_registered":
                    setup = event[1]
                    active_lidarr["notification_id"] = setup.notification_id
                    append_lidarr_log(setup.message)
                    append_lidarr_log(
                        "Lidarr is now executing its Custom Script Test event under the Lidarr service identity."
                    )
                elif event[0] == "lidarr_setup_result":
                    setup, _unused = event[1:]
                    lidarr_setup_button.configure(state="normal")
                    lidarr_status.set(setup.message)
                    append_lidarr_log(f"Integration setup failed: {setup.message}")
                elif event[0] == "lidarr_setup_tested":
                    notification_id, success, message = event[1:]
                    lidarr_setup_button.configure(state="normal")
                    lidarr_status.set(message)
                    append_lidarr_log(
                        f"Lidarr Custom Script test: {'SUCCESS' if success else 'FAILED'}."
                    )
                    append_lidarr_log(message)
                    if success:
                        append_lidarr_log(
                            f"Managed Lidarr notification ID: {notification_id}. The Test event contained no album; genuine pending imports remain eligible for normal monitoring."
                        )
                        append_lidarr_log(
                            "Lidarr successfully triggered the user-session task under its service identity."
                        )
                elif event[0] == "lidarr_setup_error":
                    lidarr_setup_button.configure(state="normal")
                    lidarr_status.set(
                        "Integration setup failed. See the diagnostic log."
                    )
                    append_lidarr_log(
                        "Integration setup encountered an unexpected exception."
                    )
                    append_lidarr_log(event[1])
                elif event[0] == "lidarr_api_diagnostics":
                    append_lidarr_log("Lidarr's own Custom Script diagnostics:")
                    append_lidarr_log(event[1])
                elif event[0] == "lidarr_monitor_error":
                    append_lidarr_log(f"Direct Lidarr API monitoring error: {event[1]}")
                elif event[0] == "lidarr_monitor_recovered":
                    append_lidarr_log(
                        "Direct Lidarr API monitoring connection recovered."
                    )
                elif event[0] == "lidarr_log_monitor_error":
                    append_lidarr_log(
                        f"Could not read Lidarr Custom Script Debug/Error logs: {event[1]}"
                    )
                elif event[0] == "lidarr_log_monitor_recovered":
                    append_lidarr_log(
                        "Lidarr Custom Script Debug/Error log monitoring recovered."
                    )
                elif event[0] == "lidarr_remote_log":
                    append_lidarr_log(f"Lidarr: {event[1]}")
                elif event[0] == "lidarr_imports":
                    initial_poll = bool(event[2]) if len(event) > 2 else False
                    auto_process = should_auto_process_lidarr_import(
                        launched_by_lidarr=lidarr_wake_startup_pending,
                        initial_history_poll=initial_poll,
                    )
                    if initial_poll:
                        lidarr_wake_startup_pending = False
                    queue_lidarr_imports(event[1], auto_process=auto_process)
                elif event[0] == "lidarr_initial_poll_complete":
                    lidarr_wake_startup_pending = False
                elif event[0] == "lidarr_import_consent_required":
                    # The app was already open when these new albums arrived.
                    # Ask only about the new arrivals, never the older deferred queue.
                    new_keys = set(lidarr_new_imports_waiting)
                    lidarr_new_imports_waiting.clear()
                    lidarr_queue_consent["prompt_pending"] = False
                    if new_keys:
                        album_count = len(new_keys)
                        album_word = "album" if album_count == 1 else "albums"
                        answer = messagebox.askyesno(
                            "New Lidarr album imported",
                            f"{album_count} new Lidarr {album_word} arrived.\n\n"
                            f"Process {'it' if album_count == 1 else 'them'} now? "
                            "Choose No to add them to the queue.",
                            parent=root,
                        )
                        if answer:
                            lidarr_auto_approved_folders.update(new_keys)
                            status_value.set(
                                "New Lidarr album approved; starting processing."
                            )
                            refresh_pending_lidarr_view()
                            start_lidarr_import_worker()
                        else:
                            refresh_pending_lidarr_view()
                            status_value.set(
                                "New Lidarr album added to the pending queue."
                            )
                elif event[0] == "lidarr_restored_queue_consent_required":
                    count = event[1]
                    answer = messagebox.askyesno(
                        "Resume deferred Lidarr albums?",
                        f"{count} previously deferred album(s) were restored.\n\n"
                        "Would you like to resume those albums now?",
                        parent=root,
                    )
                    if answer:
                        resume_lidarr_queue()
                    else:
                        refresh_pending_lidarr_view()
                        status_value.set(
                            "Previously deferred Lidarr albums remain queued."
                        )
                elif event[0] == "lidarr_pending_updated":
                    refresh_pending_lidarr_view()
                elif event[0] == "lidarr_import_started":
                    imported_album = event[1]
                    folder = imported_album.track_paths[0].parent
                    running = True
                    folder_value.set(str(folder))
                    show_view(frame)
                    root.deiconify()
                    root.lift()
                    root.focus_force()
                    preview_button.configure(state="disabled")
                    process_button.configure(state="disabled")
                    browse_button.configure(state="disabled")
                    status_value.set(
                        f"Processing Lidarr album {imported_album.album_id}…"
                    )
                    append_log(f"\\n--- Automatic Lidarr processing: {folder} ---")
                    append_log(
                        f"Queue position: now processing; {len(lidarr_pending_imports)} album(s) waiting."
                    )
                    if not progress_bar.winfo_ismapped():
                        progress_bar.pack(side="right", padx=(8, 0))
                    progress_bar.start(12)
                    cancel_button.configure(state="normal")
                elif event[0] == "lidarr_import_log":
                    append_lidarr_log(event[1])
                    append_log(event[1])
                elif event[0] == "lidarr_import_progress":
                    status_value.set(event[1])
                    append_lidarr_log(event[1])
                    append_log(event[1])
                elif event[0] == "lidarr_import_cancelled":
                    imported_album, reason = event[1:]
                    progress_bar.stop()
                    progress_bar.pack_forget()
                    running = False
                    cancel_button.configure(state="disabled")
                    preview_button.configure(state="normal")
                    process_button.configure(state="normal")
                    browse_button.configure(state="normal")
                    status_value.set(
                        "Album processing cancelled. Original files were retained; "
                        "use Resume queued Lidarr albums when you are ready."
                    )
                    refresh_pending_lidarr_view()
                    append_log(
                        f"Cancelled Lidarr album {imported_album.album_id}: {reason}"
                    )
                    append_log(
                        "The cancelled import remains queued until you explicitly resume it."
                    )
                elif event[0] == "cancelled":
                    reason, was_preview = event[1:]
                    progress_bar.stop()
                    progress_bar.pack_forget()
                    running = False
                    active_lidarr_cancel["event"] = None
                    cancel_button.configure(state="disabled")
                    preview_button.configure(state="normal")
                    process_button.configure(state="normal")
                    browse_button.configure(state="normal")
                    status_value.set(
                        "Processing cancelled. Original album files were retained."
                    )
                    append_log(reason)
                elif event[0] == "lidarr_import_finished":
                    imported_album, result, error_text = event[1:]
                    progress_bar.stop()
                    progress_bar.pack_forget()
                    running = False
                    active_lidarr_cancel["event"] = None
                    cancel_button.configure(state="disabled")
                    preview_button.configure(state="normal")
                    process_button.configure(state="normal")
                    browse_button.configure(state="normal")
                    if error_text is not None:
                        status_value.set(
                            "Automatic processing failed. See the processing log."
                        )
                        append_log(
                            "Automatic Lidarr processing failed. This import event "
                            "is acknowledged and will not be retried automatically."
                        )
                    elif result is CommandResult.SUCCESS:
                        status_value.set("Lidarr album completed successfully.")
                        append_log(
                            "Automatic Lidarr processing completed successfully."
                        )
                    elif result is CommandResult.NEEDS_REVIEW:
                        status_value.set(
                            "Album needs manual edition review; no files were changed."
                        )
                        append_log(
                            "Automatic processing stopped safely: manual edition review is required."
                        )
                    else:
                        status_value.set("Lidarr album processing failed; see the log.")
                        append_log(
                            f"Automatic processing returned: {result}. This import "
                            "event is terminal; no automatic retry will occur."
                        )
                    if error_text is not None:
                        append_lidarr_log(
                            f"Automatic processing failed for Lidarr album {imported_album.album_id}."
                        )
                        append_lidarr_log(error_text)
                    elif result is CommandResult.SUCCESS:
                        append_lidarr_log(
                            f"Lidarr album {imported_album.album_id} was processed successfully."
                        )
                    elif result is CommandResult.NEEDS_REVIEW:
                        append_lidarr_log(
                            f"Lidarr album {imported_album.album_id} needs manual edition review."
                        )
                    else:
                        append_lidarr_log(
                            f"Lidarr album {imported_album.album_id} finished with "
                            f"result: {result}. No automatic retry will occur."
                        )
                elif event[0] == "lidarr_import_worker_idle":
                    lidarr_import_worker["active"] = False
                    refresh_pending_lidarr_view()
                    start_lidarr_import_worker()
                elif event[0] == "lidarr_wake_requested":
                    append_lidarr_log("Received a Lidarr wake-up request.")
                    wake_event = lidarr_monitor_runtime.get("wake")
                    if wake_event is not None:
                        wake_event.set()
                    elif active_lidarr["connection"] is not None:
                        start_lidarr_test()
                elif event[0] == "lidarr_wake_task_removed":
                    append_lidarr_log(event[1])
                elif event[0] == "lidarr_wake_task_remove_error":
                    append_lidarr_log(f"WARNING: {event[1]}")
                elif event[0] == "lidarr_removal_result":
                    result = event[1]
                    lidarr_status.set(result.message)
                    append_lidarr_log(result.message)
                    lidarr_remove_button.configure(
                        state="normal"
                        if active_lidarr["connected"] and not result.removed
                        else "disabled"
                    )
                    lidarr_setup_button.configure(
                        state="normal"
                        if active_lidarr["connected"]
                        and lidarr_source_script_path.is_file()
                        else "disabled"
                    )
                    if result.removed:
                        active_lidarr["notification_id"] = None
                elif event[0] == "lidarr_removal_error":
                    lidarr_status.set(
                        "Could not remove the integration. See the diagnostic log."
                    )
                    lidarr_remove_button.configure(state="normal")
                    lidarr_setup_button.configure(
                        state="normal"
                        if active_lidarr["connected"]
                        and lidarr_source_script_path.is_file()
                        else "disabled"
                    )
                    append_lidarr_log(
                        "Integration removal encountered an unexpected exception."
                    )
                    append_lidarr_log(event[1])
                elif event[0] == "finished":
                    result, error, was_preview = event[1:]
                    progress_bar.stop()
                    progress_bar.pack_forget()
                    running = False
                    active_lidarr_cancel["event"] = None
                    cancel_button.configure(state="disabled")
                    preview_button.configure(state="normal")
                    process_button.configure(state="normal")
                    browse_button.configure(state="normal")
                    if error is not None:
                        status_value.set("Processing failed.")
                        append_log(f"Run failed: {error}")
                        messagebox.showerror("Nova Tag error", str(error))
                    elif result is CommandResult.SUCCESS:
                        status_value.set(
                            "Preview complete — no files changed."
                            if was_preview
                            else "Completed."
                        )
                        append_log(
                            "Preview completed successfully; no files were changed."
                            if was_preview
                            else "Album processing completed successfully."
                        )
                    elif result is CommandResult.NEEDS_REVIEW:
                        status_value.set("Manual review is required.")
                        append_log(
                            "Album processing finished: manual review is required."
                        )
                    else:
                        status_value.set("Processing failed; see the log.")
                        append_log(f"Album processing finished with result: {result}")
                    start_lidarr_import_worker()
        except queue.Empty:
            pass
        root.after(100, poll)

    def close_window() -> None:
        if running or lidarr_import_worker["active"]:
            messagebox.showwarning(
                "Processing in progress",
                "Please wait until album processing has finished before closing Nova Tag.",
            )
            return
        monitor_stop = lidarr_monitor_runtime.get("stop")
        if monitor_stop is not None:
            monitor_stop.set()
        single_instance_stop.set()
        single_instance.close()
        root_logger.removeHandler(gui_log_handler)
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", close_window)
    root.after(100, poll)
    root.after(350, start_lidarr_test)
    if wake_on_start:
        append_lidarr_log("Nova Tag was launched by the Lidarr wake-up task.")
    root.mainloop()


def _run_lidarr_connection_self_test() -> int:
    """Verify runtime dependencies and authenticated Lidarr API access."""
    from novatag.lidarr_connection import check_lidarr_connection, discover_lidarr
    from novatag.store.dependencies import DependencyStatus, check_all

    if any(result.status is not DependencyStatus.AVAILABLE for result in check_all()):
        return 1
    connection = discover_lidarr()
    if connection is None:
        return 1
    return 0 if check_lidarr_connection(connection).success else 1


def _run_lidarr_event() -> int:
    """Run the Lidarr adapter headlessly and retain diagnostics beside the app."""
    from contextlib import redirect_stderr, redirect_stdout

    from novatag.gui_runtime import configure_portable_data_directory
    from novatag.lidarr_integration import main as lidarr_main
    from novatag.store.dependencies import app_data_directory

    data_directory = configure_portable_data_directory() or app_data_directory()
    data_directory.mkdir(parents=True, exist_ok=True)
    log_path = data_directory / "lidarr-integration.log"
    with log_path.open("a", encoding="utf-8") as log_file:
        log_file.write("\n--- Lidarr event invocation ---\n")
        log_file.flush()
        with redirect_stdout(log_file), redirect_stderr(log_file):
            return lidarr_main()


if __name__ == "__main__":
    if "--lidarr-self-test" in sys.argv[1:]:
        raise SystemExit(_run_lidarr_connection_self_test())
    if "--lidarr-event" in sys.argv[1:]:
        raise SystemExit(_run_lidarr_event())
    try:
        main(wake_on_start="--lidarr-wake" in sys.argv[1:])
    except Exception:
        error_text = traceback.format_exc()
        try:
            import tkinter as tk
            from tkinter import messagebox

            root = tk.Tk()
            root.withdraw()
            messagebox.showerror(
                "Nova Tag | Enhanced Apple Music Tagging could not start",
                "Nova Tag encountered a startup error. Details:\n\n" + error_text,
            )
            root.destroy()
        except Exception:
            data_directory = Path(
                os.environ.get("NOVATAG_DATA_DIR")
                or (Path.home() / ".local" / "share" / "novatag-Nova-Tag")
            )
            try:
                data_directory.mkdir(parents=True, exist_ok=True)
                (data_directory / "startup-error.log").write_text(
                    error_text, encoding="utf-8"
                )
            except OSError:
                pass
