"""I test non devono MAI toccare l'archivio vero dell'utente: tutto lavora in una cartella temporanea."""
import os
import sys
import tempfile

os.environ["CASSAFORTE_HOME"] = tempfile.mkdtemp(prefix="cassaforte-test-")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
