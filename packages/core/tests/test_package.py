import unittest


class PackageTest(unittest.TestCase):
    def test_package_imports(self):
        import coolhunter_core

        self.assertEqual(coolhunter_core.__name__, "coolhunter_core")


if __name__ == "__main__":
    unittest.main()
