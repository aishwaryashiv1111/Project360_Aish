import os
import tempfile

os.environ.setdefault("DATABASE_URL", f"sqlite:///{tempfile.mkdtemp()}/test.db")
os.environ["SEED_DEMO"] = "true"
os.environ.setdefault("DEMO_PASSWORD", "Project360!")  # tests only; real copies set their own in .env
os.environ["SCHEDULER"] = "off"
os.environ.setdefault("JWT_SECRET", "test-secret-key-that-is-long-enough-123")  # gitleaks:allow  (test-only key)
os.environ.setdefault("CONVERSATIONS", "on")  # the WhatsApp/call tests need it; test_conversations_hidden switches it off
os.environ.setdefault("CRM_SOURCE", "project360")  # most tests exercise the built-in CRM; test_zoho_source switches it
