import tempfile
import unittest
from pathlib import Path

from check_strings import check_tree

DEFAULT = """<?xml version="1.0" encoding="utf-8"?>
<resources>
    <string name="app_name">Touch Revived</string>
    <string name="log_swf_output">SWF: %1$s KiB</string>
    <string name="log_apk_assembled">APK assembled: %1$s MiB, %2$s entries</string>
    <plurals name="log_signed">
        <item quantity="one">Signed and verified (%1$d certificate)</item>
        <item quantity="other">Signed and verified (%1$d certificates)</item>
    </plurals>
</resources>
"""

PORTUGUESE = """<?xml version="1.0" encoding="utf-8"?>
<resources>
    <string name="app_name">Touch Revived</string>
    <string name="log_swf_output">SWF: %1$s KiB</string>
    <string name="log_apk_assembled">APK montado: %1$s MiB, %2$s entradas</string>
    <plurals name="log_signed">
        <item quantity="one">Assinado e verificado (%1$d certificado)</item>
        <item quantity="other">Assinado e verificado (%1$d certificados)</item>
    </plurals>
</resources>
"""

RUSSIAN = """<?xml version="1.0" encoding="utf-8"?>
<resources>
    <string name="app_name">Touch Revived</string>
    <string name="log_swf_output">SWF: %1$s KiB</string>
    <string name="log_apk_assembled">APK собран: %1$s MiB, записей: %2$s</string>
    <plurals name="log_signed">
        <item quantity="one">Подписано и проверено (%1$d сертификат)</item>
        <item quantity="few">Подписано и проверено (%1$d сертификата)</item>
        <item quantity="many">Подписано и проверено (%1$d сертификатов)</item>
        <item quantity="other">Подписано и проверено (%1$d сертификата)</item>
    </plurals>
</resources>
"""


class CheckStringsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.res = Path(self.temp.name)
        self.write("values", DEFAULT)

    def write(self, locale, body):
        directory = self.res / locale
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "strings.xml").write_text(body, encoding="utf-8")

    def test_clean_locale_passes(self):
        self.write("values-pt", PORTUGUESE)
        self.write("values-ru", RUSSIAN)
        self.assertEqual([], check_tree(self.res))

    def test_missing_key_is_reported(self):
        self.write(
            "values-pt",
            PORTUGUESE.replace(
                '<string name="log_apk_assembled">APK montado: %1$s MiB, %2$s entradas</string>', ""
            ),
        )
        self.assertIn("missing string log_apk_assembled", "\n".join(check_tree(self.res)))

    def test_extra_key_is_reported(self):
        self.write("values-pt", PORTUGUESE.replace("</resources>", '<string name="log_removed">Alt</string>\n</resources>'))
        self.assertIn("extra string log_removed", "\n".join(check_tree(self.res)))

    def test_placeholder_order_mismatch_is_reported(self):
        self.write(
            "values-pt",
            PORTUGUESE.replace("%1$s MiB, %2$s entradas", "%2$s MiB, %1$s entradas"),
        )
        self.assertIn("placeholders differ for log_apk_assembled", "\n".join(check_tree(self.res)))

    def test_dropped_placeholder_is_reported(self):
        self.write("values-pt", PORTUGUESE.replace("%1$s MiB, %2$s entradas", "%1$s MiB"))
        self.assertIn("placeholders differ for log_apk_assembled", "\n".join(check_tree(self.res)))

    def test_russian_needs_four_plural_forms(self):
        self.write(
            "values-ru",
            RUSSIAN.replace('<item quantity="few">Подписано и проверено (%1$d сертификата)</item>\n        ', "")
            .replace('<item quantity="many">Подписано и проверено (%1$d сертификатов)</item>\n        ', ""),
        )
        self.assertIn("log_signed has quantities", "\n".join(check_tree(self.res)))

    def test_english_plural_forms_do_not_fit_russian(self):
        self.write("values-ru", RUSSIAN.replace("</resources>", "").replace(
            """    <plurals name="log_signed">
        <item quantity="one">Подписано и проверено (%1$d сертификат)</item>
        <item quantity="few">Подписано и проверено (%1$d сертификата)</item>
        <item quantity="many">Подписано и проверено (%1$d сертификатов)</item>
        <item quantity="other">Подписано и проверено (%1$d сертификата)</item>
    </plurals>
""",
            """    <plurals name="log_signed">
        <item quantity="one">Подписано и проверено (%1$d сертификат)</item>
        <item quantity="other">Подписано и проверено (%1$d сертификата)</item>
    </plurals>
</resources>
""",
        ))
        self.assertIn("log_signed has quantities", "\n".join(check_tree(self.res)))

    def test_overlong_log_line_is_reported(self):
        self.write(
            "values-ru",
            RUSSIAN.replace(
                "APK собран: %1$s MiB, записей: %2$s",
                "Итоговый файл пакета был успешно собран после применения всех патчей: %1$s MiB, всего записей %2$s",
            ),
        )
        self.assertIn("log_apk_assembled is", "\n".join(check_tree(self.res)))

    def test_repository_tree_is_consistent(self):
        self.assertEqual([], check_tree())


if __name__ == "__main__":
    unittest.main()
