import unittest

from json_response import parse_json_response


class LenientJsonTests(unittest.TestCase):
    def test_plain_json(self):
        self.assertEqual(parse_json_response('{"a": 1}', "X"), {"a": 1})

    def test_prose_before_and_after(self):
        self.assertEqual(parse_json_response('Here:\n{"a": 1}\nThanks', "X"), {"a": 1})

    def test_array_with_trailing_text(self):
        self.assertEqual(parse_json_response('[{"b": 2}] done', "X"), [{"b": 2}])

    def test_no_json_still_raises_value_error(self):
        with self.assertRaises(ValueError) as ctx:
            parse_json_response("no json here", "DAX Translation Agent")
        self.assertIn("DAX Translation Agent returned invalid JSON", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
