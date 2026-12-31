"""Windows single-instance coordination for the desktop GUI and Lidarr wake task."""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable


_MUTEX_NAME = r"Local\NovaTagGuiMutex"
_EVENT_NAME = r"Local\NovaTagGuiWake"
_ERROR_ALREADY_EXISTS = 183
_EVENT_MODIFY_STATE = 0x0002
_WAIT_OBJECT_0 = 0
_WAIT_TIMEOUT = 258


class WindowsSingleInstance:
    """Own a per-session mutex and receive wake requests through a named event."""

    def __init__(self, kernel32, mutex_handle, event_handle):
        self._kernel32 = kernel32
        self._mutex_handle = mutex_handle
        self._event_handle = event_handle
        self._closed = False
        self._listener: threading.Thread | None = None

    @classmethod
    def acquire(cls):
        """Return the owner instance, or signal the already-running GUI and return None."""
        if os.name != "nt":
            return cls(None, None, None)
        import ctypes

        ctypes.set_last_error(0)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.argtypes = [
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_wchar_p,
        ]
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        kernel32.OpenEventW.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_wchar_p]
        kernel32.OpenEventW.restype = ctypes.c_void_p
        kernel32.SetEvent.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.ReleaseMutex.argtypes = [ctypes.c_void_p]
        kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        kernel32.WaitForSingleObject.restype = ctypes.c_uint32
        mutex = kernel32.CreateMutexW(None, True, _MUTEX_NAME)
        if not mutex:
            raise OSError(
                ctypes.get_last_error(), "Could not create Nova Tag's instance mutex."
            )
        if ctypes.get_last_error() == _ERROR_ALREADY_EXISTS:
            kernel32.CloseHandle(mutex)
            event = None
            for _ in range(40):
                event = kernel32.OpenEventW(_EVENT_MODIFY_STATE, False, _EVENT_NAME)
                if event:
                    break
                time.sleep(0.05)
            if event:
                kernel32.SetEvent(event)
                kernel32.CloseHandle(event)
                return None
            # The first instance may still be creating its event; do not silently
            # discard the wake request if startup is unusually slow.
            return None
        kernel32.CreateEventW.argtypes = [
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_wchar_p,
        ]
        kernel32.CreateEventW.restype = ctypes.c_void_p
        event = kernel32.CreateEventW(None, False, False, _EVENT_NAME)
        if not event:
            kernel32.ReleaseMutex(mutex)
            kernel32.CloseHandle(mutex)
            raise OSError(
                ctypes.get_last_error(), "Could not create Nova Tag's wake event."
            )
        return cls(kernel32, mutex, event)

    def start_listener(
        self,
        callback: Callable[[], None],
        stop_event: threading.Event,
    ) -> None:
        """Forward named-event signals to a thread-safe GUI event queue."""
        if self._kernel32 is None or self._event_handle is None:
            return

        def listen() -> None:
            while not stop_event.is_set():
                result = self._kernel32.WaitForSingleObject(self._event_handle, 500)
                if result == _WAIT_OBJECT_0:
                    callback()
                elif result != _WAIT_TIMEOUT:
                    return

        self._listener = threading.Thread(
            target=listen,
            name="NovaTagWakeListener",
            daemon=True,
        )
        self._listener.start()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._listener is not None:
            self._listener.join(timeout=1)
        if self._kernel32 is not None:
            if self._event_handle:
                self._kernel32.CloseHandle(self._event_handle)
            if self._mutex_handle:
                self._kernel32.ReleaseMutex(self._mutex_handle)
                self._kernel32.CloseHandle(self._mutex_handle)
