import sys
sys.path.insert(0, ".")
import unittest
import glob
import os

test_files = sorted(glob.glob("tests/test_*.py"))
failed = []
passed = 0
for tf in test_files:
    mod_name = tf.replace("/", ".").replace("\\", ".").replace(".py", "")
    suite = unittest.defaultTestLoader.loadTestsFromName(mod_name)
    runner = unittest.TextTestRunner(verbosity=0)
    result = runner.run(suite)
    if not result.wasSuccessful():
        print(f"FAILED: {mod_name}")
        failed.append(mod_name)
        for failure in result.failures:
            print("FAILURE:", failure[0], failure[1][:300])
        for error in result.errors:
            print("ERROR:", error[0], error[1][:300])
    else:
        passed += 1

print(f"\nSUMMARY: {passed} test modules passed, {len(failed)} failed: {failed}")
