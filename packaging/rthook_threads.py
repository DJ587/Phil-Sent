# PyInstaller runtime hook: runs before any application import, so numpy and the BLAS it
# loads see one thread (PHASE_C.md 6). app/runtime.py does the same for source runs.
import os

for _k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[_k] = "1"
