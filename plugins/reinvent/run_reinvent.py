"""Runs REINVENT 4's command in its own process, as the worker starts it (worker.py, `command`).

On Windows REINVENT 4 does not start: reinvent/utils/hw_report.py begins with `import resource`, a module Python has
on macOS and Linux alone (at 4.8.24+80a8d21, line 6), though it calls it only where the system is not Windows (line
111). So that this one import succeeds, a `resource` is put in its place, before REINVENT 4 is imported, that holds the
two names the import is for - `RUSAGE_SELF` and `getrusage` - and `getrusage` gives the one value REINVENT 4 reads from
it, `ru_maxrss`: this process's real peak memory, as Windows says it (its peak working set), in KiB, the unit
`ru_maxrss` has on Linux. Where the system has a `resource` of its own - macOS - nothing is replaced.
"""

import platform
import sys
import types


def peak_working_set_kib():
    """This process's peak working set, in KiB, as Windows gives it (GetProcessMemoryInfo, PeakWorkingSetSize)."""
    import ctypes
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("PageFaultCount", wintypes.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
    kernel32.K32GetProcessMemoryInfo.restype = wintypes.BOOL
    counters = Counters()
    counters.cb = ctypes.sizeof(Counters)
    if not kernel32.K32GetProcessMemoryInfo(kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
        raise ctypes.WinError(ctypes.get_last_error())
    return int(counters.PeakWorkingSetSize) // 1024


def install(peak=peak_working_set_kib):
    """On Windows, a `resource` module that REINVENT 4 can import, its `peak` the process's peak memory in KiB.
    Gives True where it put one in place, False where the system is not Windows and nothing was touched."""
    if platform.system() != "Windows":
        return False
    stand_in = types.ModuleType("resource")
    stand_in.RUSAGE_SELF = 0

    class Usage:
        """What `getrusage` gives: the one value REINVENT 4 reads."""

        def __init__(self):
            self.ru_maxrss = int(peak())

    def getrusage(who):
        if who != stand_in.RUSAGE_SELF:
            raise ValueError("only RUSAGE_SELF is known here")
        return Usage()

    stand_in.getrusage = getrusage
    sys.modules["resource"] = stand_in
    return True


def main():
    install()
    from reinvent.Reinvent import main_script

    sys.argv[0] = "reinvent"
    main_script()


if __name__ == "__main__":
    main()
