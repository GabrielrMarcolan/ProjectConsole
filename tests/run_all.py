"""Run the whole suite (build.bat step 2). Exits 0 only when every test passed.

After the Qt tests the process crashes while Windows unloads the DLLs (seen:
0xC0000409, a segmentation fault), even through os._exit. cmd reads that crash
code as negative, so build.bat went on after failed tests. TerminateProcess
ends the process with the real result and unloads nothing."""
import ctypes
import os
import sys
import unittest
from ctypes import wintypes

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))      # the project root: tests import app.*
code = 2
try:
    result = unittest.main(module=None, argv=[sys.argv[0], "discover", "-s", HERE], exit=False).result
    code = 0 if result.wasSuccessful() and result.testsRun else 1
finally:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.flush()
        except Exception:
            pass
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.TerminateProcess.argtypes = (wintypes.HANDLE, wintypes.UINT)
    kernel32.TerminateProcess(kernel32.GetCurrentProcess(), code)
