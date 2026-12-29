"""OSGi's filters (RFC 1960's LDAP syntax) over a dictionary of attributes, and versions as OSGi compares them."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from plugpoints import Filter, Version

PROVIDER = {
    "language": "ru",
    "Strength": 2,
    "speed": 1.5,
    "local": True,
    "kinds": ["text", "caption"],
    "name": "qwen 4b",
}


def matches(text: str, attributes: dict | None = None) -> bool:
    return Filter(text).matches(PROVIDER if attributes is None else attributes)


class FilterTest(unittest.TestCase):
    def test_equal_present_and_names_in_any_case(self):
        self.assertTrue(matches("(language=ru)"))
        self.assertFalse(matches("(language=en)"))
        self.assertTrue(matches("(strength=2)"))  # attribute names ignore case
        self.assertTrue(matches("(language=*)"))
        self.assertFalse(matches("(missing=*)"))
        self.assertFalse(matches("(missing=ru)"))

    def test_and_or_not(self):
        self.assertTrue(matches("(&(language=ru)(strength>=2))"))
        self.assertFalse(matches("(&(language=ru)(strength>=3))"))
        self.assertTrue(matches("(|(language=en)(strength<=2))"))
        self.assertTrue(matches("(!(language=en))"))
        self.assertTrue(matches("( & (language=ru) (strength=2) )"))  # spaces between parts

    def test_values_read_as_the_attributes_type(self):
        self.assertTrue(matches("(strength>=1)"))  # a number, not text: "10" > "2" would be wrong as text
        self.assertTrue(matches("(strength<=10)"))
        self.assertTrue(matches("(speed>=1.25)"))
        self.assertTrue(matches("(local=true)"))
        self.assertFalse(matches("(local=false)"))
        self.assertFalse(matches("(strength>=many)"))  # not a number: no match, no error

    def test_lists_match_by_any_item(self):
        self.assertTrue(matches("(kinds=caption)"))
        self.assertFalse(matches("(kinds=ocr)"))

    def test_substrings_and_families(self):  # kept's "text:" families as a filter
        self.assertTrue(matches("(type=text:*)", {"type": "text:ocr"}))
        self.assertFalse(matches("(type=text:*)", {"type": "file:video"}))
        self.assertTrue(matches("(name=q*4*)"))
        self.assertTrue(matches("(name=*4b)"))
        self.assertFalse(matches("(name=*0.8b)"))

    def test_approximately_ignores_case_and_spaces(self):
        self.assertTrue(matches("(name~=Qwen4B)"))

    def test_escapes(self):
        self.assertTrue(matches(r"(title=a \(b\) c\*)", {"title": "a (b) c*"}))
        self.assertFalse(matches(r"(title=a\*)", {"title": "abc"}))

    def test_a_value_escaped_matches_itself_only(self):
        value = "a(b)*c" + chr(92) + "d"
        made = Filter(f"(x={Filter.escape(value)})")
        self.assertTrue(made.matches({"x": value}))
        self.assertFalse(made.matches({"x": "a(b)xc" + chr(92) + "d"}))  # the star is no wildcard once escaped

    def test_filters_joined(self):
        self.assertEqual(Filter.all("(a=1)", None, "", Filter("(b=2)")), "(&(a=1)(b=2))")
        self.assertEqual(Filter.any("(a=1)", "(b=2)"), "(|(a=1)(b=2))")
        self.assertEqual(Filter.all("(a=1)"), "(a=1)")  # one alone as it is
        self.assertEqual(Filter.all(None, ""), "")  # nothing: matches everything where a filter is optional
        with self.assertRaises(ValueError):
            Filter.all("(a=1)", "b=2")  # each must parse

    def test_versions(self):
        self.assertTrue(matches("(&(version>=1.2)(!(version>=2.0)))", {"version": Version.parse("1.4.0")}))
        self.assertFalse(matches("(version>=1.2)", {"version": Version.parse("1.1.9")}))
        self.assertLess(Version.parse("1.2"), Version.parse("1.10"))
        self.assertEqual(str(Version.parse("1.2.3.beta")), "1.2.3.beta")
        with self.assertRaises(ValueError):
            Version.parse("one")

    def test_a_filter_that_does_not_parse_says_so(self):
        for bad in ("language=ru", "(language=ru", "(&)", "(language)", "(a=(b))", "(a=1)x"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                Filter(bad)


if __name__ == "__main__":
    unittest.main()
