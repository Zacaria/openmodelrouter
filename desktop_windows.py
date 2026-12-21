"""Owned Windows subprocess trees. No taskkill/PID-name fallback."""

import ctypes
from ctypes import wintypes as w
import subprocess
import threading

SIZE_T = ctypes.c_size_t
_owner_job = None
_owner_lock = threading.Lock()


class BasicLimits(ctypes.Structure):
    _fields_ = [
        ("process_time", ctypes.c_int64),
        ("job_time", ctypes.c_int64),
        ("flags", w.DWORD),
        ("minimum", SIZE_T),
        ("maximum", SIZE_T),
        ("active", w.DWORD),
        ("affinity", SIZE_T),
        ("priority", w.DWORD),
        ("scheduling", w.DWORD),
    ]


class IOCounters(ctypes.Structure):
    _fields_ = [
        (name, ctypes.c_uint64)
        for name in (
            "reads",
            "writes",
            "other",
            "read_bytes",
            "write_bytes",
            "other_bytes",
        )
    ]


class ExtendedLimits(ctypes.Structure):
    _fields_ = [
        ("basic", BasicLimits),
        ("io", IOCounters),
        ("process_memory", SIZE_T),
        ("job_memory", SIZE_T),
        ("peak_process_memory", SIZE_T),
        ("peak_job_memory", SIZE_T),
    ]


class ThreadEntry(ctypes.Structure):
    _fields_ = [
        ("size", w.DWORD),
        ("usage", w.DWORD),
        ("thread", w.DWORD),
        ("owner", w.DWORD),
        ("base_priority", w.LONG),
        ("delta_priority", w.LONG),
        ("flags", w.DWORD),
    ]


class Job:
    def __init__(self):
        self.handle = None
        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        signatures = {
            "CreateJobObjectW": ([ctypes.c_void_p, w.LPCWSTR], w.HANDLE),
            "SetInformationJobObject": (
                [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD],
                w.BOOL,
            ),
            "AssignProcessToJobObject": ([w.HANDLE, w.HANDLE], w.BOOL),
            "GetCurrentProcess": ([], w.HANDLE),
            "TerminateJobObject": ([w.HANDLE, w.UINT], w.BOOL),
            "CloseHandle": ([w.HANDLE], w.BOOL),
            "CreateToolhelp32Snapshot": ([w.DWORD, w.DWORD], w.HANDLE),
            "Thread32First": ([w.HANDLE, ctypes.POINTER(ThreadEntry)], w.BOOL),
            "Thread32Next": ([w.HANDLE, ctypes.POINTER(ThreadEntry)], w.BOOL),
            "OpenThread": ([w.DWORD, w.BOOL, w.DWORD], w.HANDLE),
            "ResumeThread": ([w.HANDLE], w.DWORD),
        }
        for name, (args, result) in signatures.items():
            fn = getattr(self.kernel, name)
            fn.argtypes, fn.restype = args, result
        self.handle = self.kernel.CreateJobObjectW(None, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        limits = ExtendedLimits()
        limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not self.kernel.SetInformationJobObject(
            self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)
        ):
            error = ctypes.get_last_error()
            self.close()
            raise ctypes.WinError(error)

    def assign(self, process):
        self.assign_handle(int(process._handle))

    def assign_handle(self, handle):
        if not self.kernel.AssignProcessToJobObject(self.handle, handle):
            raise ctypes.WinError(ctypes.get_last_error())

    def resume(self, process):
        snapshot = self.kernel.CreateToolhelp32Snapshot(4, 0)  # TH32CS_SNAPTHREAD
        if snapshot == ctypes.c_void_p(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        threads = []
        try:
            entry = ThreadEntry()
            entry.size = ctypes.sizeof(entry)
            present = self.kernel.Thread32First(snapshot, ctypes.byref(entry))
            while present:
                if entry.owner == process.pid:
                    threads.append(entry.thread)
                present = self.kernel.Thread32Next(snapshot, ctypes.byref(entry))
            if ctypes.get_last_error() != 18:  # ERROR_NO_MORE_FILES
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            self.kernel.CloseHandle(snapshot)
        if len(threads) != 1:
            raise OSError("suspended worker must have exactly one primary thread")
        thread = self.kernel.OpenThread(2, False, threads[0])  # THREAD_SUSPEND_RESUME
        if not thread:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            if self.kernel.ResumeThread(thread) != 1:
                raise OSError("worker primary thread was not suspended exactly once")
        finally:
            self.kernel.CloseHandle(thread)

    def close(self):
        if self.handle:
            handle, self.handle = self.handle, None
            self.kernel.CloseHandle(handle)


def ensure_owner_job():
    # Keep this handle until process exit. Children inherit membership at
    # creation, covering a crash before their per-worker job is assigned.
    global _owner_job
    with _owner_lock:
        if _owner_job is None:
            job = Job()
            try:
                job.assign_handle(job.kernel.GetCurrentProcess())
            except BaseException:
                job.close()
                raise
            _owner_job = job


def spawn(argv, **kwargs):
    ensure_owner_job()
    job = Job()
    process = None
    try:
        flags = kwargs.pop("creationflags", 0)
        if flags & 0x01000000:  # CREATE_BREAKAWAY_FROM_JOB
            raise ValueError("worker cannot escape owner job")
        process = subprocess.Popen(argv, creationflags=flags | 4 | 0x08000000, **kwargs)
        job.assign(process)
        process.omr_job = job
        job.resume(process)
        return process
    except BaseException:
        if process is not None:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=5)
            for stream in (process.stdin, process.stdout, process.stderr):
                if stream is not None:
                    stream.close()
        job.close()
        raise


def terminate(process):
    job = getattr(process, "omr_job", None)
    if job is not None:
        job.close()  # kills the entire tree, including after the leader exits
    elif process.poll() is None:
        process.kill()
