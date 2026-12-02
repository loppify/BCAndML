import sys
import unittest

if __name__ == "__main__":
    sys.path.insert(0, ".")
    suite = unittest.defaultTestLoader.discover("tests")
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(not result.wasSuccessful())
