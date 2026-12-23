#!/usr/bin/env python3
import subprocess, sys
cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--onefile", "--windowed",
       "--name", "puppy-photos", "--collect-all", "photoscore", "puppy_photos.py"]
print("Running:", " ".join(cmd)); raise SystemExit(subprocess.call(cmd))
