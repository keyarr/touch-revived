"""Consistency checks for the app translations.

Every `values-*` directory is compared against the English default in `values/`:

- the same string and plural names, with no missing or extra key;
- the same placeholders (`%1$s`, `%2$d`, ...) per key, which is where machine
  translation normally breaks;
- exactly the plural quantities the language needs (`ru` has four forms, `ja`,
  `ko` and `zh` only one), so `(s)` suffixes never leak into the UI;
- a length ceiling for `log_*` lines, which share an 11sp monospace row.

Run `python3 tools/check_strings.py` or through `python3 -m unittest discover -s tools`.
"""

import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

RES_DIR = Path(__file__).resolve().parent.parent / "app" / "src" / "main" / "res"
DEFAULT_DIR = "values"

# Android resolves the plural form through CLDR, so each language must ship exactly
# these quantities. Anything else either never renders or renders for the wrong count.
# A new locale must be listed here with the forms CLDR gives its language; without an
# entry the checker assumes the English one/other pair.
PLURAL_QUANTITIES = {
    "values": {"one", "other"},
    "values-pt": {"one", "other"},
    "values-ru": {"one", "few", "many", "other"},
}

PLACEHOLDER = re.compile(r"%(?:(\d+)\$)?([sdf])")
LOG_LENGTH_FACTOR = 1.8
LOG_LENGTH_SLACK = 12


def read_strings(path):
    """Returns ({name: text}, {name: {quantity: text}}) for one strings.xml."""
    root = ET.parse(path).getroot()
    strings = {}
    plurals = {}
    for element in root:
        name = element.get("name")
        if element.tag == "string":
            strings[name] = "".join(element.itertext())
        elif element.tag == "plurals":
            plurals[name] = {
                item.get("quantity"): "".join(item.itertext())
                for item in element.findall("item")
            }
    return strings, plurals


def placeholders(text):
    # Order is significant: swapping %1$s and %2$s silently reorders the arguments.
    return [(int(index) if index else 0, kind) for index, kind in PLACEHOLDER.findall(text)]


def masked(text):
    return PLACEHOLDER.sub("XX", text)


def check_tree(res_dir=RES_DIR):
    """Returns a list of human readable problems; empty means every locale is consistent."""
    res_dir = Path(res_dir)
    errors = []
    default_strings, default_plurals = read_strings(res_dir / DEFAULT_DIR / "strings.xml")

    for locale_dir in sorted(p for p in res_dir.iterdir() if p.is_dir() and p.name.startswith("values")):
        if locale_dir.name == DEFAULT_DIR:
            continue
        path = locale_dir / "strings.xml"
        locale = locale_dir.name
        if not path.is_file():
            errors.append(f"{locale}: missing strings.xml")
            continue
        strings, plurals = read_strings(path)

        for key in sorted(default_strings.keys() - strings.keys()):
            errors.append(f"{locale}: missing string {key}")
        for key in sorted(strings.keys() - default_strings.keys()):
            errors.append(f"{locale}: extra string {key}")

        for key in sorted(default_strings.keys() & strings.keys()):
            expected = placeholders(default_strings[key])
            actual = placeholders(strings[key])
            if expected != actual:
                errors.append(f"{locale}: placeholders differ for {key}: {actual} != {expected}")
            if key.startswith("log_"):
                limit = round(len(masked(default_strings[key])) * LOG_LENGTH_FACTOR) + LOG_LENGTH_SLACK
                if len(masked(strings[key])) > limit:
                    errors.append(
                        f"{locale}: {key} is {len(masked(strings[key]))} chars, limit is {limit}"
                    )

        for key in sorted(default_plurals.keys() - plurals.keys()):
            errors.append(f"{locale}: missing plurals {key}")
        for key in sorted(plurals.keys() - default_plurals.keys()):
            errors.append(f"{locale}: extra plurals {key}")

        required = PLURAL_QUANTITIES.get(locale, PLURAL_QUANTITIES[DEFAULT_DIR])
        for key in sorted(default_plurals.keys() & plurals.keys()):
            quantities = set(plurals[key])
            if quantities != required:
                errors.append(
                    f"{locale}: {key} has quantities {sorted(quantities)}, expected {sorted(required)}"
                )
            for quantity in sorted(quantities & required):
                # The default has no `few`/`many` form; reuse its `other` placeholder shape.
                template = default_plurals[key].get(quantity) or default_plurals[key]["other"]
                expected = placeholders(template)
                actual = placeholders(plurals[key][quantity])
                if expected != actual:
                    errors.append(
                        f"{locale}: placeholders differ for {key}[{quantity}]: {actual} != {expected}"
                    )

    return errors


def main():
    errors = check_tree()
    for error in errors:
        print(error)
    if errors:
        print(f"{len(errors)} problem(s) in the app strings", file=sys.stderr)
        return 1
    print("App strings are consistent")
    return 0


if __name__ == "__main__":
    sys.exit(main())
