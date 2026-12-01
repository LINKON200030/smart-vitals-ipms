# Smart Vitals IPMS - CMS22301 Intelligent Systems
# Author: Shahadat Hossain | Student ID: 98165624 | BSc Computer Science, Ravensbourne University London
"""Settings come from environment variables (see .env.example). Nothing secret is hard-coded for real use."""
import os

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./smartvitals.db")
JWT_SECRET = os.getenv("JWT_SECRET", "dev-only-change-me-dev-only-change-me")
JWT_MINUTES = int(os.getenv("JWT_MINUTES", "30"))
SERVICE_KEY = os.getenv("SERVICE_KEY", "dev-only-service-key")
API_URL = os.getenv("API_URL", "http://localhost:8000")
ESCALATE_HIGH_S = int(os.getenv("ESCALATE_HIGH_S", "300"))     # High-risk patients: 5 minutes
ESCALATE_OTHER_S = int(os.getenv("ESCALATE_OTHER_S", "900"))   # everyone else: 15 minutes
EPISODE_GAP_MIN = int(os.getenv("EPISODE_GAP_MIN", "15"))      # quiet minutes that end an alert episode
DEMO_PATIENTS = int(os.getenv("DEMO_PATIENTS", "12"))
DEMO_SEED = int(os.getenv("DEMO_SEED", "99"))                  # different from the training seed (7)
MQTT_HOST = os.getenv("MQTT_HOST", "localhost")
MQTT_PORT = int(os.getenv("MQTT_PORT", "1883"))
MQTT_TLS_CA = os.getenv("MQTT_TLS_CA", "")                     # path to the CA certificate; empty = no TLS (tests only)
MQTT_SECRET = os.getenv("MQTT_SECRET", "dev-only-mqtt-secret")
SEAM = os.getenv("SEAM", "adapter")                          # tolerant | strict | adapter (see contract.py)
SILENCE_MIN = int(os.getenv("SILENCE_MIN", "15"))            # no readings for this long = a notice
REFRESH_SECONDS = int(os.getenv("REFRESH_SECONDS", "10"))    # dashboard polling interval (ADR 4)
