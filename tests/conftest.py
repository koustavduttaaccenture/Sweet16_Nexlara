import os
import tempfile

# Isolate tests from the real audit.db (must run before nexlara settings are first loaded).
os.environ["AUDIT_DB_PATH"] = os.path.join(tempfile.mkdtemp(), "test_audit.db")
