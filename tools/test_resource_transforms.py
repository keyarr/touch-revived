import unittest

from resource_transforms import apply


SAMPLE_CABMOD = (
    '<view>'
    '<text id="text2locprivate" text="old"/>'
    '<text id="ttboldtext112ttlargetextlocprivate" text="old"/>'
    '<text id="text22locprivate" text="old"/>'
    '<text id="text3locprivate" text="old"/>'
    '<ttactiontext id="text11" text="old"/>'
    '<text id="text321locprivate" text="old"/>'
    '<text id="text322locprivate" text="old"/>'
    '<text id="text31ttlargetext" text="old"/>'
    '<ttactiontext id="text111" text="old"/>'
    '</view>'
)

SAMPLE_THRESHOLD_FS = (
    '/*$$$ \n'
    '<filter id="thresholdShader" label="Threshold" category="effects" vartype="custom" >\n'
    '\t<var varname="color1" label="Color 1" type="coloralpha" default="ff000000" />\n'
    '\t<var varname="color2" label="Color 2" type="coloralpha" default="ffffffff" />\n'
    '\t<var varname="threshold" label="Threshold" type="number" numFactor="100" min="0" max="1" default="0.5" />\n'
    '\t<var varname="smoothness" label="Smoothness" type="number" numFactor="100" min="0" max="1" default="0" />\r'
    '</filter>\n'
    '*/\n'
    'precision highp float;\n\n'
    'uniform float threshold;\n\n'
    'varying vec2 mainTexCoord;\n'
    'void main() { gl_FragColor = vec4(1.0); }\n'
)

SAMPLE_COMIC_FS = (
    '/*$$$ \n'
    '<filter id="comicShader" label="Posterize" category="effects" vartype="custom" >\n'
    '\t<var varname="threshold" label="Colors" type="number" min="1" max="30" default="5" />\n'
    '\t<var varname="edgeStrength" label="Edge Strength" type="number" min="1" max="20" default="12" />\n'
    '\t<var varname="edgeLevel" label="Edge Level" type="number" numFactor="100" min="0" max="1" default="0.4" />\n'
    '</filter>\n'
    '*/\n'
    'precision highp float;\n\n'
    'varying vec2 mainTexCoord;\n'
    'void main() { gl_FragColor = vec4(1.0); }\n'
)

SAMPLE_POSTERIZE_FS = (
    '/*$$$ \n'
    '<filter id="posterizeShader" label="Posterize" category="effects" vartype="custom" >\n'
    '\t<var varname="numColors" label="Colors" type="number" min="1" max="32" default="6" />\n'
    '</filter>\n'
    '*/\n'
    'precision highp float;\n\n'
    'uniform float numColors;\n\n'
    'varying vec2 mainTexCoord;\n'
    'void main() { gl_FragColor = vec4(1.0); }\n'
)

SAMPLE_REPLACECOLOR_FS = (
    '/*$$$ \n'
    '<filter id="replaceColorShader" label="Replace Color" category="generic" vartype="custom">\n'
    '\t<var varname="sampleColor" label="Sample Color" type="color" default="000000" />\n'
    '\t<var varname="replaceColor" label="Sample Color" type="coloralpha" default="ffff00ff" />\n'
    '\t<var varname="threshold" label="Threshold" type="number" numFactor="100" min="0.01" max="1" default="0.25" />\n'
    '\t<var varname="intensity" label="Amount" type="number" numFactor="100" min="0" max="1" default="1.0" />\n'
    '</filter>\n'
    '*/\n'
    'uniform vec3 sampleColor;\n\nuniform vec4 replaceColor;\n\nuniform float threshold;\n\nuniform float intensity;\n'
    'varying vec2 mainTexCoord;\n'
    'void main() { gl_FragColor = vec4(1.0); }\n'
)


class ResourceTransformsTest(unittest.TestCase):
    def test_catalog_preserves_encoding_line_endings_and_unrelated_lines(self):
        source = '"$$$/TTGallery/Adobe Photoshop Touch=Original"\r\n"keep=value"\r\n'.encode("utf-16")
        result = apply("assets/resource/application/en/application.zstrings", source)
        self.assertEqual(
            '"$$$/TTGallery/Adobe Photoshop Touch=Ps Touch"\r\n"keep=value"\r\n'
            '"$$$/private/GoURL/FacebookPage=https://github.com/keyarr/air-touch-64"\n',
            result.decode("utf-16"),
        )

    def test_catalog_supports_ko_zh_cn_and_zh_tw_locales(self):
        source = '"$$$/TTGallery/Adobe Photoshop Touch=Original"\n'.encode("utf-16")
        for locale in ("ko", "zh-CN", "zh-TW"):
            result = apply(f"assets/resource/application/{locale}/application.zstrings", source)
            self.assertIn('"$$$/TTGallery/Adobe Photoshop Touch=Ps Touch"', result.decode("utf-16"))

    def test_catalog_requires_expected_key_count(self):
        with self.assertRaisesRegex(ValueError, "expected one catalog key"):
            apply("assets/resource/application/en/application.zstrings", '"keep=value"\n'.encode("utf-16"))

    def test_about_supports_panel_cabmod_entry(self):
        result = apply(
            "assets/resource/application/gallery/ttgallerysettingspanelmodule.cabmod",
            SAMPLE_CABMOD.encode("utf-8"),
        ).decode("utf-8")
        self.assertIn('id="text31" text="$$$/ttgallerysettingsdetailpanelmodule/text/text/Project source=Project source:"', result)
        self.assertNotIn("text321locprivate", result)
        self.assertNotIn("text322locprivate", result)

    def test_shader_v1_preserves_filter_header(self):
        result = apply(
            "assets/resource/application/filters/threshold.fs",
            SAMPLE_THRESHOLD_FS.encode("utf-8"),
            "resource-v1",
        ).decode("utf-8")
        self.assertIn('<filter id="thresholdShader" label="Threshold"', result)
        self.assertIn('\t<var varname="color1" label="Color 1"', result)
        self.assertIn('\r</filter>', result)

    def test_shader_v2_normalizes_headers_and_reorders_threshold_vars(self):
        threshold_out = apply(
            "assets/resource/application/filters/threshold.fs",
            SAMPLE_THRESHOLD_FS.encode("utf-8"),
            "resource-v2",
        ).decode("utf-8")
        self.assertIn('<filter id="thresholdShader" label="$$$/Shader/Threshold=Threshold"', threshold_out)
        self.assertNotIn('\r</filter>', threshold_out)
        expected_vars = (
            '\t<var varname="threshold" label="$$$/Shader/Threshold=Threshold" type="number" numFactor="100" min="0" max="1" default="0.5" />\n'
            '\t<var varname="smoothness" label="$$$/Shader/Smoothness=Smoothness" type="number" numFactor="100" min="0" max="1" default="0" />\n'
            '\t<var varname="color1" label="$$$/Shader/Fore Color=Fore Color" type="coloralpha" default="ff000000" />\n'
            '\t<var varname="color2" label="$$$/Shader/Back Color=Back Color" type="coloralpha" default="ffffffff" />\n'
            '</filter>'
        )
        self.assertIn(expected_vars, threshold_out)

        comic_out = apply(
            "assets/resource/application/filters/comic.fs",
            SAMPLE_COMIC_FS.encode("utf-8"),
            "resource-v2",
        ).decode("utf-8")
        self.assertIn('label="$$$/Shader/Comic=Comic"', comic_out)
        self.assertIn('varname="threshold" label="$$$/Shader/Colors=Colors" type="number" min="2" max="30"', comic_out)
        self.assertIn('varname="edgeStrength" label="$$$/Shader/Intensity=Intensity"', comic_out)
        self.assertIn('varname="edgeLevel" label="$$$/Shader/Edges=Edges"', comic_out)

        posterize_out = apply(
            "assets/resource/application/filters/posterize.fs",
            SAMPLE_POSTERIZE_FS.encode("utf-8"),
            "resource-v2",
        ).decode("utf-8")
        self.assertIn('label="$$$/Shader/Posterize=Posterize"', posterize_out)
        self.assertIn('varname="numColors" label="$$$/Shader/Colors=Colors" type="number" min="2" max="32"', posterize_out)

        replace_out = apply(
            "assets/resource/application/filters/replacecolor.fs",
            SAMPLE_REPLACECOLOR_FS.encode("utf-8"),
            "resource-v2",
        ).decode("utf-8")
        self.assertIn('label="$$$/Shader/Replace Color=Replace Color"', replace_out)
        self.assertIn('varname="sampleColor" label="$$$/Shader/Sample=Sample"', replace_out)
        self.assertIn('varname="replaceColor" label="$$$/Shader/Replace=Replace"', replace_out)
        self.assertIn('varname="threshold" label="$$$/Shader/Threshold=Threshold"', replace_out)
        self.assertIn('varname="intensity" label="$$$/Shader/Amount=Amount"', replace_out)

    def test_rejects_unknown_operation(self):
        with self.assertRaisesRegex(ValueError, "unsupported resource operation"):
            apply(
                "assets/resource/application/en/application.zstrings",
                '"$$$/TTGallery/Adobe Photoshop Touch=Original"\n'.encode("utf-16"),
                "resource-v99",
            )


if __name__ == "__main__":
    unittest.main()
