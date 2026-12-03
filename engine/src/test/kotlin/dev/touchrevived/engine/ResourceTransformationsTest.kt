package dev.touchrevived.engine

import org.junit.jupiter.api.Assumptions.assumeTrue
import java.io.File
import java.util.zip.ZipEntry
import java.util.zip.ZipFile
import java.util.zip.ZipOutputStream
import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class ResourceTransformationsTest {
    @Test
    fun transformsUtf16CatalogWithoutChangingOtherLines() {
        val input = "\"$$$/TTGallery/Adobe Photoshop Touch=Original\"\r\n\"keep=value\"\r\n"
            .toByteArray(Charsets.UTF_16)
        val output = ResourceTransformations.apply(
            "assets/resource/application/en/application.zstrings",
            "resource-v1",
            input,
        ).toString(Charsets.UTF_16)
        assertEquals(
            "\"$$$/TTGallery/Adobe Photoshop Touch=Ps Touch\"\r\n\"keep=value\"\r\n" +
                "\"$$$/private/GoURL/FacebookPage=https://github.com/keyarr/air-touch-64\"\n",
            output,
        )
    }

    @Test
    fun rejectsCatalogWithMissingRequiredKey() {
        val input = "\"keep=value\"\n".toByteArray(Charsets.UTF_16)
        assertFailsWith<IllegalStateException> {
            ResourceTransformations.apply(
                "assets/resource/application/en/application.zstrings",
                "resource-v1",
                input,
            )
        }
    }

    @Test
    fun checksTransformationHashes() {
        val input = "\"$$$/TTGallery/Adobe Photoshop Touch=Original\"\n".toByteArray(Charsets.UTF_16)
        val entry = "assets/resource/application/en/application.zstrings"
        val output = ResourceTransformations.apply(entry, "resource-v1", input)
        assertFailsWith<IllegalStateException> {
            ResourceTransformations.applyVerified(entry, "resource-v1", input, "wrong", PatchEngine.sha256(output))
        }
        assertFailsWith<IllegalStateException> {
            ResourceTransformations.applyVerified(entry, "resource-v1", input, PatchEngine.sha256(input), "wrong")
        }
    }

    @Test
    fun copiesOnlyDeclaredSourceEntriesAndChecksHashes() {
        val source = File.createTempFile("source-copy", ".apk")
        try {
            ZipOutputStream(source.outputStream()).use { zip ->
                zip.putNextEntry(ZipEntry("res/raw/startga.html"))
                zip.write("source bytes".toByteArray())
                zip.closeEntry()
                zip.putNextEntry(ZipEntry("ignored"))
                zip.write("ignored".toByteArray())
                zip.closeEntry()
            }
            val engine = PatchEngine(File(source.parentFile, "copy-workspace"))
            val bytes = "source bytes".toByteArray()
            val copy = SourceCopy("res/raw/startga.html", "res/fE.html", PatchEngine.sha256(bytes))
            assertEquals(bytes.toList(), engine.readSourceCopies(source, listOf(copy)).getValue("res/fE.html").toList())
            assertFailsWith<IllegalStateException> {
                engine.readSourceCopies(source, listOf(copy.copy(sha256 = "wrong")))
            }
            assertFailsWith<IllegalStateException> {
                engine.readSourceCopies(source, listOf(copy, copy.copy(sourceEntry = "ignored")))
            }
        } finally {
            source.delete()
        }
    }

    @Test
    fun supportsKoZhCnAndZhTwLocales() {
        val input = "\"\$\$\$/TTGallery/Adobe Photoshop Touch=Original\"\n".toByteArray(Charsets.UTF_16)
        for (locale in listOf("ko", "zh-CN", "zh-TW")) {
            val output = ResourceTransformations.apply(
                "assets/resource/application/$locale/application.zstrings",
                "resource-v1",
                input,
            ).toString(Charsets.UTF_16)
            assertTrue(output.contains("\"\$\$\$/TTGallery/Adobe Photoshop Touch=Ps Touch\""))
        }
    }

    @Test
    fun supportsGalleryPanelCabmodEntry() {
        val input = (
            "<view>" +
                "<text id=\"text2locprivate\" text=\"old\"/>" +
                "<text id=\"ttboldtext112ttlargetextlocprivate\" text=\"old\"/>" +
                "<text id=\"text22locprivate\" text=\"old\"/>" +
                "<text id=\"text3locprivate\" text=\"old\"/>" +
                "<ttactiontext id=\"text11\" text=\"old\"/>" +
                "<text id=\"text321locprivate\" text=\"old\"/>" +
                "<text id=\"text322locprivate\" text=\"old\"/>" +
                "<text id=\"text31ttlargetext\" text=\"old\"/>" +
                "<ttactiontext id=\"text111\" text=\"old\"/>" +
                "</view>"
            ).toByteArray(Charsets.UTF_8)
        val output = ResourceTransformations.apply(
            "assets/resource/application/gallery/ttgallerysettingspanelmodule.cabmod",
            "resource-v1",
            input,
        ).toString(Charsets.UTF_8)
        assertTrue(output.contains("id=\"text31\" text=\"\$\$\$/ttgallerysettingsdetailpanelmodule/text/text/Project source=Project source:\""))
        assertFalse(output.contains("text321locprivate"))
        assertFalse(output.contains("text322locprivate"))
    }

    @Test
    fun shaderV1PreservesFilterHeaderAndV2NormalizesAndReordersThreshold() {
        val thresholdInput = (
            "/*$$$ \n" +
                "<filter id=\"thresholdShader\" label=\"Threshold\" category=\"effects\" vartype=\"custom\" >\n" +
                "\t<var varname=\"color1\" label=\"Color 1\" type=\"coloralpha\" default=\"ff000000\" />\n" +
                "\t<var varname=\"color2\" label=\"Color 2\" type=\"coloralpha\" default=\"ffffffff\" />\n" +
                "\t<var varname=\"threshold\" label=\"Threshold\" type=\"number\" numFactor=\"100\" min=\"0\" max=\"1\" default=\"0.5\" />\n" +
                "\t<var varname=\"smoothness\" label=\"Smoothness\" type=\"number\" numFactor=\"100\" min=\"0\" max=\"1\" default=\"0\" />\r" +
                "</filter>\n" +
                "*/\n" +
                "precision highp float;\n\n" +
                "uniform float threshold;\n\n" +
                "varying vec2 mainTexCoord;\n" +
                "void main() { gl_FragColor = vec4(1.0); }\n"
            ).toByteArray(Charsets.UTF_8)

        val v1Output = ResourceTransformations.apply(
            "assets/resource/application/filters/threshold.fs",
            "resource-v1",
            thresholdInput,
        ).toString(Charsets.UTF_8)
        assertTrue(v1Output.contains("<filter id=\"thresholdShader\" label=\"Threshold\""))
        assertTrue(v1Output.contains("\t<var varname=\"color1\" label=\"Color 1\""))
        assertTrue(v1Output.contains("\r</filter>"))

        val v2Output = ResourceTransformations.apply(
            "assets/resource/application/filters/threshold.fs",
            "resource-v2",
            thresholdInput,
        ).toString(Charsets.UTF_8)
        assertTrue(v2Output.contains("<filter id=\"thresholdShader\" label=\"\$\$\$/Shader/Threshold=Threshold\""))
        assertFalse(v2Output.contains("\r</filter>"))
        val expectedVars = (
            "\t<var varname=\"threshold\" label=\"\$\$\$/Shader/Threshold=Threshold\" type=\"number\" numFactor=\"100\" min=\"0\" max=\"1\" default=\"0.5\" />\n" +
                "\t<var varname=\"smoothness\" label=\"\$\$\$/Shader/Smoothness=Smoothness\" type=\"number\" numFactor=\"100\" min=\"0\" max=\"1\" default=\"0\" />\n" +
                "\t<var varname=\"color1\" label=\"\$\$\$/Shader/Fore Color=Fore Color\" type=\"coloralpha\" default=\"ff000000\" />\n" +
                "\t<var varname=\"color2\" label=\"\$\$\$/Shader/Back Color=Back Color\" type=\"coloralpha\" default=\"ffffffff\" />\n" +
                "</filter>"
            )
        assertTrue(v2Output.contains(expectedVars))

        val comicInput = (
            "/*$$$ \n" +
                "<filter id=\"comicShader\" label=\"Posterize\" category=\"effects\" vartype=\"custom\" >\n" +
                "\t<var varname=\"threshold\" label=\"Colors\" type=\"number\" min=\"1\" max=\"30\" default=\"5\" />\n" +
                "\t<var varname=\"edgeStrength\" label=\"Edge Strength\" type=\"number\" min=\"1\" max=\"20\" default=\"12\" />\n" +
                "\t<var varname=\"edgeLevel\" label=\"Edge Level\" type=\"number\" numFactor=\"100\" min=\"0\" max=\"1\" default=\"0.4\" />\n" +
                "</filter>\n*/\nprecision highp float;\n\nvarying vec2 mainTexCoord;\nvoid main() { gl_FragColor = vec4(1.0); }\n"
            ).toByteArray(Charsets.UTF_8)
        val comicV2 = ResourceTransformations.apply(
            "assets/resource/application/filters/comic.fs",
            "resource-v2",
            comicInput,
        ).toString(Charsets.UTF_8)
        assertTrue(comicV2.contains("label=\"\$\$\$/Shader/Comic=Comic\""))
        assertTrue(comicV2.contains("varname=\"threshold\" label=\"\$\$\$/Shader/Colors=Colors\" type=\"number\" min=\"2\" max=\"30\""))
        assertTrue(comicV2.contains("varname=\"edgeStrength\" label=\"\$\$\$/Shader/Intensity=Intensity\""))
        assertTrue(comicV2.contains("varname=\"edgeLevel\" label=\"\$\$\$/Shader/Edges=Edges\""))

        val posterizeInput = (
            "/*$$$ \n" +
                "<filter id=\"posterizeShader\" label=\"Posterize\" category=\"effects\" vartype=\"custom\" >\n" +
                "\t<var varname=\"numColors\" label=\"Colors\" type=\"number\" min=\"1\" max=\"32\" default=\"6\" />\n" +
                "</filter>\n*/\nprecision highp float;\n\nuniform float numColors;\n\nvarying vec2 mainTexCoord;\nvoid main() { gl_FragColor = vec4(1.0); }\n"
            ).toByteArray(Charsets.UTF_8)
        val posterizeV2 = ResourceTransformations.apply(
            "assets/resource/application/filters/posterize.fs",
            "resource-v2",
            posterizeInput,
        ).toString(Charsets.UTF_8)
        assertTrue(posterizeV2.contains("label=\"\$\$\$/Shader/Posterize=Posterize\""))
        assertTrue(posterizeV2.contains("varname=\"numColors\" label=\"\$\$\$/Shader/Colors=Colors\" type=\"number\" min=\"2\" max=\"32\""))

        val replaceInput = (
            "/*$$$ \n" +
                "<filter id=\"replaceColorShader\" label=\"Replace Color\" category=\"generic\" vartype=\"custom\">\n" +
                "\t<var varname=\"sampleColor\" label=\"Sample Color\" type=\"color\" default=\"000000\" />\n" +
                "\t<var varname=\"replaceColor\" label=\"Sample Color\" type=\"coloralpha\" default=\"ffff00ff\" />\n" +
                "\t<var varname=\"threshold\" label=\"Threshold\" type=\"number\" numFactor=\"100\" min=\"0.01\" max=\"1\" default=\"0.25\" />\n" +
                "\t<var varname=\"intensity\" label=\"Amount\" type=\"number\" numFactor=\"100\" min=\"0\" max=\"1\" default=\"1.0\" />\n" +
                "</filter>\n*/\n" +
                "uniform vec3 sampleColor;\n\nuniform vec4 replaceColor;\n\nuniform float threshold;\n\nuniform float intensity;\n" +
                "varying vec2 mainTexCoord;\nvoid main() { gl_FragColor = vec4(1.0); }\n"
            ).toByteArray(Charsets.UTF_8)
        val replaceV2 = ResourceTransformations.apply(
            "assets/resource/application/filters/replacecolor.fs",
            "resource-v2",
            replaceInput,
        ).toString(Charsets.UTF_8)
        assertTrue(replaceV2.contains("label=\"\$\$\$/Shader/Replace Color=Replace Color\""))
        assertTrue(replaceV2.contains("varname=\"sampleColor\" label=\"\$\$\$/Shader/Sample=Sample\""))
        assertTrue(replaceV2.contains("varname=\"replaceColor\" label=\"\$\$\$/Shader/Replace=Replace\""))
        assertTrue(replaceV2.contains("varname=\"threshold\" label=\"\$\$\$/Shader/Threshold=Threshold\""))
        assertTrue(replaceV2.contains("varname=\"intensity\" label=\"\$\$\$/Shader/Amount=Amount\""))
    }

    @Test
    fun rejectsUnknownResourceOperation() {
        val input = "\"\$\$\$/TTGallery/Adobe Photoshop Touch=Original\"\n".toByteArray(Charsets.UTF_16)
        assertFailsWith<IllegalArgumentException> {
            ResourceTransformations.apply(
                "assets/resource/application/en/application.zstrings",
                "resource-v99",
                input,
            )
        }
    }

    @Test
    fun appliesRegeneratedBundle177ResourceTransformsEndToEnd() {
        val root = findRepoRoot()
        assumeTrue(root != null, "Repo root with app/src/main/assets not found")
        val bundle = File(root!!, "app/src/main/assets/bundle-1.7.7.at64")
        val source = File(root, "air.com.adobe.pstouch_1.7.7-1007007_minAPI12(armeabi-v7a)(nodpi)_apkmirror.com.apk")
        assumeTrue(bundle.isFile && source.isFile, "1.7.7 bundle or source APK fixture not present")

        val (manifest, entries) = BundleCrypto.decryptEntries(bundle, source)
        assertTrue(manifest.resourceTransforms.isNotEmpty(), "Expected regenerated 1.7.7 bundle with resourceTransforms")

        assertEquals(listOf("assets/resource/application/about.txt"), manifest.resourceOverrides.map { it.entry })
        assertEquals(16, manifest.resourceTransforms.size)
        assertEquals(17, manifest.sourceCopies.size)

        ZipFile(source).use { apk ->
            for (transform in manifest.resourceTransforms) {
                val srcBytes = apk.getInputStream(apk.getEntry(transform.entry)).readBytes()
                ResourceTransformations.applyVerified(
                    transform.entry,
                    transform.operation,
                    srcBytes,
                    transform.inputSha256,
                    transform.outputSha256,
                )
            }
            for (copy in manifest.sourceCopies) {
                val srcBytes = apk.getInputStream(apk.getEntry(copy.sourceEntry)).readBytes()
                assertEquals(copy.sha256, PatchEngine.sha256(srcBytes), "Source copy hash mismatch for ${copy.sourceEntry}")
            }
        }
        val iconEntries = listOf("res/cH.png", "res/7j.png", "res/_J.png", "res/mS.png", "res/ly.png", "res/hW.png", "res/Ba.png")
        for (icon in iconEntries) {
            assertFalse("shell/$icon" in entries, "Launcher icon should not remain in shell/: $icon")
        }
    }

    @Test
    fun appliesRegeneratedBundle137ResourceTransformsAndIconsEndToEnd() {
        val root = findRepoRoot()
        assumeTrue(root != null, "Repo root with app/src/main/assets not found")
        val bundle = File(root!!, "app/src/main/assets/bundle.at64")
        val source = File(root, "air.com.adobe.pstouchphone_1.3.7-1003007_minAPI14(armeabi-v7a)(240,320,480,560,640dpi)_apkmirror.com.apk")
        assumeTrue(bundle.isFile && source.isFile, "1.3.7 bundle or source APK fixture not present")

        val header = BundleCrypto.readHeader(bundle)
        assertEquals(4, header.formatVersion)
        assertEquals("PS Touch Revived ARM64", header.name)
        assertEquals(null, header.packageName)

        val (manifest, entries) = BundleCrypto.decryptEntries(bundle, source)
        assertEquals(3, manifest.formatVersion)
        assertEquals("local-transform-v2", manifest.swf.operation)
        assertEquals("7af9b0b195c20c1aa3b9790f3d203dfa0af2fb39acc4164207ab8fb7af7ed830", manifest.swf.resultSha256)
        assertEquals(null, manifest.swf.patch)
        assertFalse("patches/swf.bdf" in entries)

        assertEquals(
            listOf(
                "assets/resource/application/about.txt",
                "assets/resource/application/uifonts/zh-TW/font.zstrings",
                "assets/resource/application/uifonts/zh/font.zstrings",
                "assets/resource/application/zh-TW/application.zstrings",
                "assets/resource/application/zh/application.zstrings",
            ),
            manifest.resourceOverrides.map { it.entry },
        )
        assertEquals(13, manifest.resourceTransforms.size)
        assertTrue(manifest.resourceTransforms.all { it.operation == "resource-v1" })
        assertEquals(17, manifest.sourceCopies.size)

        ZipFile(source).use { apk ->
            for (transform in manifest.resourceTransforms) {
                val srcBytes = apk.getInputStream(apk.getEntry(transform.entry)).readBytes()
                ResourceTransformations.applyVerified(
                    transform.entry,
                    transform.operation,
                    srcBytes,
                    transform.inputSha256,
                    transform.outputSha256,
                )
            }
            for (copy in manifest.sourceCopies) {
                val srcBytes = apk.getInputStream(apk.getEntry(copy.sourceEntry)).readBytes()
                assertEquals(copy.sha256, PatchEngine.sha256(srcBytes), "Source copy hash mismatch for ${copy.sourceEntry}")
            }
        }
        val iconEntries = listOf("res/cH.png", "res/7j.png", "res/_J.png", "res/mS.png", "res/ly.png", "res/hW.png", "res/Ba.png")
        for (icon in iconEntries) {
            assertFalse("shell/$icon" in entries, "Launcher icon should not remain in shell/: $icon")
        }
    }

    private fun findRepoRoot(): File? =
        File("..").takeIf { File(it, "app/src/main/assets").isDirectory }
            ?: File(".").takeIf { File(it, "app/src/main/assets").isDirectory }
}
