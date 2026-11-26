import os

SERVICES = ("gateway", "orders", "worker")
KAFKA = os.getenv("BLACKBOX_KAFKA", "localhost:9092")
TOPIC = "blackbox.orders"
GROUP = "blackbox.worker"
GATEWAY_URL = os.getenv("BLACKBOX_GATEWAY_URL", "http://localhost:8101")
ORDERS_URL = os.getenv("BLACKBOX_ORDERS_URL", "http://localhost:8102")
WORKER_URL = os.getenv("BLACKBOX_WORKER_URL", "http://localhost:8103")
INTERNAL_KEY = os.getenv("BLACKBOX_INTERNAL_KEY", "blackbox-local-control-key")
JWT_SECRET = os.getenv("BLACKBOX_JWT_SECRET", "blackbox-local-demo-signing-key-v1")
DATABASE_URL = os.getenv("BLACKBOX_DATABASE_URL", "sqlite:///./data/blackbox.sqlite")
CONTROL_URL = os.getenv("BLACKBOX_CONTROL_URL", "http://localhost:8100")
DEMO = os.getenv("BLACKBOX_DEMO", "false").lower() == "true"
POD_RESTART = os.getenv("BLACKBOX_POD_RESTART", "false").lower() == "true"
