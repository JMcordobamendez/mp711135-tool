import os

PORT = os.environ.get("MP711135_PORT", "/dev/mp711135")
BAUD = int(os.environ.get("MP711135_BAUD", "115200"))
TIMEOUT = float(os.environ.get("MP711135_TIMEOUT", "2.0"))
POLL_HZ = float(os.environ.get("MP711135_POLL_HZ", "5"))

# Optional smart plug that powers the bench (see "Bench power" in the README).
PLUG_HOST = os.environ.get("MP711135_PLUG_HOST", "")
PLUG_MAC = os.environ.get("MP711135_PLUG_MAC", "")
TAPO_EMAIL = os.environ.get("TAPO_EMAIL", "")
TAPO_PASSWORD = os.environ.get("TAPO_PASSWORD", "")
