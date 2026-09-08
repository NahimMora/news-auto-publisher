import sys
import time
from pathlib import Path

BASE_DIR = Path(__file__).parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from meta.iniciar_sesion_manual import WPP_PROFILE_DIR, X_PROFILE_DIR, crear_driver

print("Abriendo WhatsApp Web...")
d1 = crear_driver(WPP_PROFILE_DIR)
d1.get("https://web.whatsapp.com/")

print("Abriendo X (Twitter)...")
d2 = crear_driver(X_PROFILE_DIR)
d2.get("https://x.com/home")

print("Ambas ventanas abiertas. Quedan abiertas 30 minutos para escanear/loguear.")
print(f"WPP profile: {WPP_PROFILE_DIR}")
print(f"X profile: {X_PROFILE_DIR}")
time.sleep(1800)
print("Tiempo agotado, cerrando.")
try:
    d1.quit()
except Exception:
    pass
try:
    d2.quit()
except Exception:
    pass
