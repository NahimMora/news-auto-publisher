import os
import subprocess
import sys
import time

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))

scripts = [
    os.path.join(SCRIPT_DIR, "fb_client.py"),
]

for i, script in enumerate(scripts):
    print(f"Iniciando {script}...", flush=True)

    subprocess.run([sys.executable, "-u", script], check=True)

    # opcional: esperar un poco entre scripts
    time.sleep(1)
