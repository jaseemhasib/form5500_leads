import unittest

from lead_miner.search import SerpApiCreditError, SerpApiError, raise_for_serpapi_error


class SerpApiErrorTests(unittest.TestCase):
    def test_credit_error_detection(self):
        with self.assertRaises(SerpApiCreditError):
            raise_for_serpapi_error({"error": "Your account has exhausted its search credits."})

    def test_generic_error_detection(self):
        with self.assertRaises(SerpApiError):
            raise_for_serpapi_error({"error": "Invalid request."})

    def test_success_payload_does_not_raise(self):
        raise_for_serpapi_error({"organic_results": []})


if __name__ == "__main__":
    unittest.main()
