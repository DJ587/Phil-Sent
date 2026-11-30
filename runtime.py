"""Process settings that must be in place BEFORE numpy (or anything that loads BLAS) is
imported (PHASE_C.md 6). Import this module first, from the entry point.

One BLAS/OpenMP thread: B0 showed inference is bitwise identical at 1-16 threads, and one
thread keeps the interface responsive on the dual-core minimum-spec machine. The frozen build
also sets these in a PyInstaller runtime hook, which runs before any application import.
"""
import os

THREAD_VARS = ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")
for _k in THREAD_VARS:
    os.environ[_k] = "1"
