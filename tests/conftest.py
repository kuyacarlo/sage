import os

# Dummy settings so importing sage.config (and modules that pull it in) works in tests.
os.environ.setdefault("DB_URL", "postgresql://x:x@127.0.0.1:1/x")
os.environ.setdefault("NOTION_REDIRECT_URI", "http://localhost/cb")
os.environ.setdefault("FERNET_KEY", "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY=")
