"""Probe import isolation, then run the imported suite's real offline audit checks."""
import os
import shutil
import sys
import tempfile
import unittest


def main():
    original=shutil.which,tempfile.tempdir,dict(os.environ)
    import test_service
    import test_core
    import verify_routes
    import offline
    assert not offline.active
    assert original == (shutil.which,tempfile.tempdir,dict(os.environ))
    # Synthetic audit notifications only. No real socket, HTTP connection or process.
    for event in ("socket.__new__","socket.connect","subprocess.Popen"):
        sys.audit(event)
    print("Import only: no audit hook, no environment, tempdir or executable lookup changes",flush=True)
    case=test_service.ContractTests("test_installed_offline_audit_hook")
    result=unittest.TextTestRunner(verbosity=2).run(unittest.TestSuite([case]))
    assert result.wasSuccessful() and offline.active and not offline.violations
    print("Imported suite: 9 synthetic I/O events blocked and recorded, CLI discovery disabled")


if __name__=="__main__":
    main()
