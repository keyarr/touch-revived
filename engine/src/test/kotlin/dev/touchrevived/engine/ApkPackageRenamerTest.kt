package dev.touchrevived.engine

import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import org.junit.jupiter.api.Assumptions.assumeTrue
import java.io.ByteArrayOutputStream
import java.io.DataOutputStream
import java.io.File
import java.nio.file.Files
import java.security.MessageDigest
import java.util.zip.ZipEntry
import java.util.zip.ZipFile
import java.util.zip.ZipOutputStream
import javax.crypto.Cipher
import javax.crypto.SecretKeyFactory
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.PBEKeySpec
import javax.crypto.spec.SecretKeySpec
import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertNull
import kotlin.test.assertTrue

class ApkPackageRenamerTest {
    @Test
    fun renamesShorterEqualAndLongerPackagesInUtf16AndUtf8Axml() {
        val targets = listOf(
            "a.b", // shorter
            "air.org.psccrevived.p5touch", // equal length (27)
            "air.org.psccrevived.pstouch177", // longer
            "com.example.very.long.package.name.for.alignment.testing", // much longer
        )
        for (utf8 in listOf(false, true)) {
            val axml = buildSyntheticAxml(utf8 = utf8, sortedFlag = true)
            for (target in targets) {
                val (oldPkg, renamed) = ApkPackageRenamer.renameManifest(axml, target)
                assertEquals("air.org.psccrevived.pstouch", oldPkg)
                val spOffset = readU16LE(renamed, 2)
                assertEquals(0, readU32LE(renamed, spOffset + 16) and 0x0001, "SORTED_FLAG must be cleared")
                val strings = readStringPoolStrings(renamed)
                assertTrue(target in strings, "Expected $target in string pool (utf8=$utf8)")
                assertTrue("$target.provider" in strings, "Expected $target.provider in string pool")
                assertTrue("$target.air_file_provider" in strings, "Expected $target.air_file_provider in string pool")
                assertTrue(
                    "air.org.psccrevived.pstouch.AIRAppEntry" in strings,
                    "AIRAppEntry must remain untouched",
                )
                assertEquals(renamed.size, readU32LE(renamed, 4))
                val (prevPkg, restored) = ApkPackageRenamer.renameManifest(renamed, "air.org.psccrevived.pstouch")
                assertEquals(target, prevPkg)
                assertEquals(readStringPoolStrings(axml), readStringPoolStrings(restored))
            }
        }
    }

    @Test
    fun rewritesSemicolonSeparatedAuthoritiesAndPrefixExtensionWithoutDoubleRewrite() {
        val axml = buildSyntheticAxml(
            utf8 = false,
            authorities1 = "air.org.psccrevived.pstouch.provider;air.org.psccrevived.pstouch.sync;com.other.provider",
        )
        val newPkg = "air.org.psccrevived.pstouch.v2"
        val (oldPkg, renamed) = ApkPackageRenamer.renameManifest(axml, newPkg)
        assertEquals("air.org.psccrevived.pstouch", oldPkg)
        val strings = readStringPoolStrings(renamed)
        assertTrue(
            "air.org.psccrevived.pstouch.v2.provider;air.org.psccrevived.pstouch.v2.sync;com.other.provider" in strings,
        )
        assertTrue("$newPkg.air_file_provider" in strings)
    }

    @Test
    fun rejectsSharedStringPoolIndexAcrossTargetAndNonTargetAttributes() {
        val axml = buildSyntheticAxml(utf8 = false, sharePackageWithActivityName = true)
        val err = assertFailsWith<IllegalArgumentException> {
            ApkPackageRenamer.renameManifest(axml, "air.org.psccrevived.pstouch177")
        }
        assertTrue(err.message.orEmpty().contains("shared with another attribute"))
    }

    @Test
    fun samePackageIsNoOp() {
        val axml = buildSyntheticAxml(utf8 = false)
        val (oldPkg, renamedManifest) = ApkPackageRenamer.renameManifest(axml, "air.org.psccrevived.pstouch")
        assertEquals("air.org.psccrevived.pstouch", oldPkg)
        assertContentEquals(axml, renamedManifest)

        val arsc = buildSyntheticArsc("air.org.psccrevived.pstouch")
        val renamedArsc = ApkPackageRenamer.renameResourcesArsc(
            arsc,
            "air.org.psccrevived.pstouch",
            "air.org.psccrevived.pstouch",
        )
        assertContentEquals(arsc, renamedArsc)
    }

    @Test
    fun rejectsInvalidPackageNames() {
        val axml = buildSyntheticAxml(utf8 = false)
        val invalid = listOf(
            "",
            "pstouch",
            "123.pstouch",
            "air.org.ps-touch",
            "air..pstouch",
            "a." + "b".repeat(126),
        )
        for (pkg in invalid) {
            assertFailsWith<IllegalArgumentException>("Expected failure for $pkg") {
                ApkPackageRenamer.renameManifest(axml, pkg)
            }
        }
    }

    @Test
    fun renamesResourcesArscPackageSlotAndValidatesOldPackage() {
        val arsc = buildSyntheticArsc("air.org.psccrevived.pstouch")
        for (target in listOf("a.b", "air.org.psccrevived.pstouch177", "com.example.another.pkg")) {
            val renamed = ApkPackageRenamer.renameResourcesArsc(arsc, "air.org.psccrevived.pstouch", target)
            assertEquals(arsc.size, renamed.size)
            assertEquals(target, readArscPackageName(renamed))
        }
        val mismatchErr = assertFailsWith<IllegalArgumentException> {
            ApkPackageRenamer.renameResourcesArsc(arsc, "com.wrong.package", "a.b")
        }
        assertTrue(mismatchErr.message.orEmpty().contains("Expected resources.arsc package"))

        val wrongIdArsc = buildSyntheticArsc("android", packageId = 0x01)
        assertFailsWith<IllegalArgumentException> {
            ApkPackageRenamer.renameResourcesArsc(wrongIdArsc, "android", "a.b")
        }
    }

    @Test
    fun repoBundlesDeclareExpectedPackageNames() {
        val root = findRepoRoot()
        assumeTrue(root != null, "Repo root with app/src/main/assets not found")
        val bundle137 = File(root!!, "app/src/main/assets/bundle.at64")
        val bundle177 = File(root, "app/src/main/assets/bundle-1.7.7.at64")
        assumeTrue(bundle137.isFile && bundle177.isFile, "Bundle assets not present")

        assertNull(BundleCrypto.readHeader(bundle137).packageName)
        assertEquals("air.org.psccrevived.pstouch177", BundleCrypto.readHeader(bundle177).packageName)
    }

    @Test
    fun renamesRealBundle177ManifestAndResources() {
        val root = findRepoRoot()
        assumeTrue(root != null, "Repo root with app/src/main/assets not found")
        val bundle = File(root!!, "app/src/main/assets/bundle-1.7.7.at64")
        val source = File(root, "air.com.adobe.pstouch_1.7.7-1007007_minAPI12(armeabi-v7a)(nodpi)_apkmirror.com.apk")
        assumeTrue(bundle.isFile && source.isFile, "1.7.7 bundle or source APK fixture not present")

        val header = BundleCrypto.readHeader(bundle)
        assertEquals("air.org.psccrevived.pstouch177", header.packageName)

        val (manifest, entries) = BundleCrypto.decryptEntries(bundle, source)
        assertEquals("air.org.psccrevived.pstouch177", manifest.packageName)

        val rawManifest = entries.getValue("shell/AndroidManifest.xml")
        val (oldPkg, renamedManifest) = ApkPackageRenamer.renameManifest(rawManifest, manifest.packageName!!)
        assertEquals("air.org.psccrevived.pstouch", oldPkg)
        val strings = readStringPoolStrings(renamedManifest)
        assertTrue("air.org.psccrevived.pstouch177" in strings)
        assertTrue("air.org.psccrevived.pstouch177.provider" in strings)
        assertTrue("air.org.psccrevived.pstouch177.air_file_provider" in strings)
        assertTrue("air.org.psccrevived.pstouch.AIRAppEntry" in strings)

        val rawArsc = entries.getValue("shell/resources.arsc")
        val renamedArsc = ApkPackageRenamer.renameResourcesArsc(rawArsc, oldPkg, manifest.packageName!!)
        assertEquals("air.org.psccrevived.pstouch177", readArscPackageName(renamedArsc))
    }

    @Test
    fun patchEnginePrecedenceOverrideManifestAndNullAndMissingArsc() {
        val temp = Files.createTempDirectory("at64-rename-int-").toFile()
        try {
            val sourceApk = File(temp, "source.apk")
            val swfBytes = "FWS-dummy-swf".encodeToByteArray()
            val cabBytes = "<cab/>".encodeToByteArray()
            val dexBytes = "dex\n035\u0000".encodeToByteArray()
            ZipOutputStream(sourceApk.outputStream()).use { zip ->
                zip.putNextEntry(ZipEntry("assets/TTPixel.swf")); zip.write(swfBytes); zip.closeEntry()
                zip.putNextEntry(ZipEntry("assets/CABConfig.xml")); zip.write(cabBytes); zip.closeEntry()
                zip.putNextEntry(ZipEntry("classes.dex")); zip.write(dexBytes); zip.closeEntry()
            }
            val sourceSha = PatchEngine.sha256(sourceApk)
            val swfSha = PatchEngine.sha256(swfBytes)
            val identity = SigningStore.loadOrCreate(File(temp, "keys"))
            val engine = PatchEngine(File(temp, "work"))

            fun buildBundle(name: String, manifestPkg: String?, includeArsc: Boolean): File {
                val bundleFile = File(temp, name)
                val manifest = BundleManifest(
                    formatVersion = 2,
                    name = "test",
                    version = "1.0",
                    source = SourceSpec(
                        sha256 = listOf(sourceSha),
                        requiredEntries = listOf("assets/TTPixel.swf", "assets/CABConfig.xml"),
                        swfEntry = "assets/TTPixel.swf",
                    ),
                    swf = SwfPatch(patch = "patches/swf.bdf", sourceSha256 = swfSha, resultSha256 = swfSha),
                    packageName = manifestPkg,
                )
                val header = BundleHeader(
                    formatVersion = 3,
                    name = manifest.name,
                    version = manifest.version,
                    source = manifest.source,
                    packageName = manifestPkg,
                )
                val zipBytes = ByteArrayOutputStream().apply {
                    ZipOutputStream(this).use { zip ->
                        zip.putNextEntry(ZipEntry("manifest.json"))
                        zip.write(Json.encodeToString(manifest).toByteArray())
                        zip.closeEntry()
                        zip.putNextEntry(ZipEntry("patches/swf.bdf"))
                        zip.write(bsdiffEmptyPatch(swfBytes.size))
                        zip.closeEntry()
                        zip.putNextEntry(ZipEntry("shell/AndroidManifest.xml"))
                        zip.write(buildSyntheticAxml(utf8 = false))
                        zip.closeEntry()
                        if (includeArsc) {
                            zip.putNextEntry(ZipEntry("shell/resources.arsc"))
                            zip.write(buildSyntheticArsc("air.org.psccrevived.pstouch"))
                            zip.closeEntry()
                        }
                    }
                }.toByteArray()
                writeEncryptedBundle(bundleFile, sourceApk, header, zipBytes)
                return bundleFile
            }

            // 1. manifest=null, override=null -> no-op
            val nullBundle = buildBundle("null.at64", manifestPkg = null, includeArsc = true)
            val outNull = File(temp, "out-null.apk")
            engine.patch(sourceApk, nullBundle, outNull, identity) { }
            assertEquals(1, ApkSigning.verify(outNull).size)
            assertEquals("air.org.psccrevived.pstouch", readApkManifestPackage(outNull))

            // 2. manifest=pkg177, override=null -> uses manifest.packageName
            val pkgBundle = buildBundle("pkg.at64", manifestPkg = "air.org.psccrevived.pstouch177", includeArsc = true)
            val outManifest = File(temp, "out-manifest.apk")
            engine.patch(sourceApk, pkgBundle, outManifest, identity) { }
            assertEquals(1, ApkSigning.verify(outManifest).size)
            assertEquals("air.org.psccrevived.pstouch177", readApkManifestPackage(outManifest))
            assertEquals("air.org.psccrevived.pstouch177", readApkArscPackage(outManifest))

            // 3. manifest=pkg177, override=com.custom.app -> override wins
            val outOverride = File(temp, "out-override.apk")
            engine.patch(sourceApk, pkgBundle, outOverride, identity, packageNameOverride = "com.custom.app") { }
            assertEquals(1, ApkSigning.verify(outOverride).size)
            assertEquals("com.custom.app", readApkManifestPackage(outOverride))
            assertEquals("com.custom.app", readApkArscPackage(outOverride))

            // 4. missing resources.arsc when renaming -> clear error
            val noArscBundle = buildBundle("noarsc.at64", manifestPkg = "air.org.psccrevived.pstouch177", includeArsc = false)
            val err = assertFailsWith<IllegalStateException> {
                engine.patch(sourceApk, noArscBundle, File(temp, "out-fail.apk"), identity) { }
            }
            assertTrue(err.message.orEmpty().contains("resources.arsc missing"))
        } finally {
            temp.deleteRecursively()
        }
    }

    private fun readApkManifestPackage(apk: File): String = ZipFile(apk).use { zip ->
        val bytes = zip.getInputStream(zip.getEntry("AndroidManifest.xml")).use { it.readBytes() }
        val (pkg, _) = ApkPackageRenamer.renameManifest(bytes, "com.probe.pkg")
        pkg
    }

    private fun readApkArscPackage(apk: File): String = ZipFile(apk).use { zip ->
        val bytes = zip.getInputStream(zip.getEntry("resources.arsc")).use { it.readBytes() }
        readArscPackageName(bytes)
    }

    private fun bsdiffEmptyPatch(size: Int): ByteArray {
        // Minimal valid BSDIFF40 header producing an identical copy of size bytes
        val ctrl = ByteArrayOutputStream().apply {
            writeOffT(size) // diff len
            writeOffT(0) // extra len
            writeOffT(0) // seek
        }.toByteArray()
        val ctrlBz2 = bzip2Compress(ctrl)
        val diffBz2 = bzip2Compress(ByteArray(size))
        val extraBz2 = bzip2Compress(ByteArray(0))
        return ByteArrayOutputStream().apply {
            write("BSDIFF40".toByteArray(Charsets.US_ASCII))
            writeOffT(ctrlBz2.size)
            writeOffT(diffBz2.size)
            writeOffT(size)
            write(ctrlBz2)
            write(diffBz2)
            write(extraBz2)
        }.toByteArray()
    }

    private fun ByteArrayOutputStream.writeOffT(value: Int) {
        for (i in 0 until 8) {
            write(if (i < 4) (value ushr (i * 8)) and 0xFF else 0)
        }
    }

    private fun bzip2Compress(data: ByteArray): ByteArray = ByteArrayOutputStream().apply {
        org.apache.commons.compress.compressors.bzip2.BZip2CompressorOutputStream(this).use { it.write(data) }
    }.toByteArray()

    private fun writeEncryptedBundle(out: File, source: File, header: BundleHeader, plaintextZip: ByteArray) {
        val digest = MessageDigest.getInstance("SHA-512")
        ZipFile(source).use { zip ->
            for (name in listOf(header.source.swfEntry, "assets/CABConfig.xml", "classes.dex")) {
                val bytes = zip.getInputStream(zip.getEntry(name)).use { it.readBytes() }
                digest.update(java.nio.ByteBuffer.allocate(8).putLong(bytes.size.toLong()).array())
                digest.update(bytes)
            }
        }
        val salt = ByteArray(16) { (it + 1).toByte() }
        val iv = ByteArray(12) { (it + 2).toByte() }
        val password = digest.digest().joinToString("") { "%02x".format(it) }.toCharArray()
        val keyBytes = SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256")
            .generateSecret(PBEKeySpec(password, salt, 120_000, 256)).encoded
        val headerBytes = Json.encodeToString(header).toByteArray()
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, SecretKeySpec(keyBytes, "AES"), GCMParameterSpec(128, iv))
        cipher.updateAAD(headerBytes)
        val ciphertext = cipher.doFinal(plaintextZip)
        DataOutputStream(out.outputStream()).use { data ->
            data.write("AT64".toByteArray(Charsets.US_ASCII))
            data.writeInt(header.formatVersion)
            data.write(salt)
            data.write(iv)
            data.writeInt(headerBytes.size)
            data.write(headerBytes)
            data.write(ciphertext)
        }
    }

    private fun findRepoRoot(): File? =
        File("..").takeIf { File(it, "app/src/main/assets").isDirectory }
            ?: File(".").takeIf { File(it, "app/src/main/assets").isDirectory }

    private fun buildSyntheticAxml(
        utf8: Boolean,
        sortedFlag: Boolean = false,
        authorities1: String = "air.org.psccrevived.pstouch.provider",
        sharePackageWithActivityName: Boolean = false,
    ): ByteArray {
        val strings = listOf(
            "manifest",
            "package",
            "air.org.psccrevived.pstouch",
            "application",
            "activity",
            "name",
            "air.org.psccrevived.pstouch.AIRAppEntry",
            "provider",
            "authorities",
            authorities1,
            "air.org.psccrevived.pstouch.air_file_provider",
        )
        val spData = ByteArrayOutputStream()
        val offsets = IntArray(strings.size)
        for ((i, s) in strings.withIndex()) {
            offsets[i] = spData.size()
            if (utf8) {
                val b = s.toByteArray(Charsets.UTF_8)
                spData.write(s.length)
                spData.write(b.size)
                spData.write(b)
                spData.write(0)
            } else {
                writeU16LE(spData, s.length)
                for (ch in s) writeU16LE(spData, ch.code)
                writeU16LE(spData, 0)
            }
        }
        while (spData.size() % 4 != 0) spData.write(0)
        val spHeaderSize = 28
        val stringsStart = spHeaderSize + strings.size * 4
        val spChunkSize = stringsStart + spData.size()
        val spOut = ByteArrayOutputStream()
        writeU16LE(spOut, 0x0001)
        writeU16LE(spOut, spHeaderSize)
        writeU32LE(spOut, spChunkSize)
        writeU32LE(spOut, strings.size)
        writeU32LE(spOut, 0)
        writeU32LE(spOut, (if (utf8) 0x0100 else 0) or (if (sortedFlag) 0x0001 else 0))
        writeU32LE(spOut, stringsStart)
        writeU32LE(spOut, 0)
        for (off in offsets) writeU32LE(spOut, off)
        spOut.write(spData.toByteArray())

        val elems = ByteArrayOutputStream()
        writeStartElement(elems, elemIdx = 0, attrNameIdx = 1, attrValIdx = 2) // manifest package
        writeStartElement(
            elems,
            elemIdx = 4,
            attrNameIdx = 5,
            attrValIdx = if (sharePackageWithActivityName) 2 else 6,
        ) // activity name
        writeStartElement(elems, elemIdx = 7, attrNameIdx = 8, attrValIdx = 9) // provider authorities 1
        writeStartElement(elems, elemIdx = 7, attrNameIdx = 8, attrValIdx = 10) // provider authorities 2

        val fileSize = 8 + spChunkSize + elems.size()
        val out = ByteArrayOutputStream()
        writeU16LE(out, 0x0003)
        writeU16LE(out, 8)
        writeU32LE(out, fileSize)
        out.write(spOut.toByteArray())
        out.write(elems.toByteArray())
        return out.toByteArray()
    }

    private fun writeStartElement(out: ByteArrayOutputStream, elemIdx: Int, attrNameIdx: Int, attrValIdx: Int) {
        val chunkSize = 16 + 20 + 20
        writeU16LE(out, 0x0102)
        writeU16LE(out, 16)
        writeU32LE(out, chunkSize)
        writeU32LE(out, 1)
        writeU32LE(out, -1)
        writeU32LE(out, -1)
        writeU32LE(out, elemIdx)
        writeU16LE(out, 20)
        writeU16LE(out, 20)
        writeU16LE(out, 1)
        writeU16LE(out, 0)
        writeU16LE(out, 0)
        writeU16LE(out, 0)
        writeU32LE(out, -1)
        writeU32LE(out, attrNameIdx)
        writeU32LE(out, attrValIdx)
        writeU16LE(out, 8)
        out.write(0)
        out.write(0x03)
        writeU32LE(out, attrValIdx)
    }

    private fun buildSyntheticArsc(pkgName: String, packageId: Int = 0x7f): ByteArray {
        val pkgChunkSize = 288
        val out = ByteArrayOutputStream()
        writeU16LE(out, 0x0002)
        writeU16LE(out, 12)
        writeU32LE(out, 12 + pkgChunkSize)
        writeU32LE(out, 1)
        writeU16LE(out, 0x0200)
        writeU16LE(out, 288)
        writeU32LE(out, pkgChunkSize)
        writeU32LE(out, packageId)
        val slot = ByteArray(256)
        for (i in pkgName.indices) {
            slot[i * 2] = (pkgName[i].code and 0xFF).toByte()
            slot[i * 2 + 1] = ((pkgName[i].code ushr 8) and 0xFF).toByte()
        }
        out.write(slot)
        out.write(ByteArray(20))
        return out.toByteArray()
    }

    private fun readArscPackageName(arsc: ByteArray): String {
        var offset = readU16LE(arsc, 2)
        while (offset + 8 <= arsc.size) {
            val chunkType = readU16LE(arsc, offset)
            val chunkSize = readU32LE(arsc, offset + 4)
            if (chunkType == 0x0200 && readU32LE(arsc, offset + 8) == 0x7f) {
                val slotStart = offset + 12
                val sb = StringBuilder()
                for (i in 0 until 128) {
                    val ch = (arsc[slotStart + i * 2].toInt() and 0xFF) or
                        ((arsc[slotStart + i * 2 + 1].toInt() and 0xFF) shl 8)
                    if (ch == 0) break
                    sb.append(ch.toChar())
                }
                return sb.toString()
            }
            offset += chunkSize
        }
        error("No 0x7f package chunk found in resources.arsc")
    }

    private fun readStringPoolStrings(axml: ByteArray): List<String> {
        val spOffset = readU16LE(axml, 2)
        val spHeaderSize = readU16LE(axml, spOffset + 2)
        val stringCount = readU32LE(axml, spOffset + 8)
        val flags = readU32LE(axml, spOffset + 16)
        val stringsStart = readU32LE(axml, spOffset + 20)
        val isUtf8 = (flags and 0x0100) != 0
        return List(stringCount) { i ->
            val rel = readU32LE(axml, spOffset + spHeaderSize + i * 4)
            var pos = spOffset + stringsStart + rel
            if (isUtf8) {
                if ((axml[pos++].toInt() and 0x80) != 0) pos++
                val b0 = axml[pos++].toInt() and 0xFF
                val len = if ((b0 and 0x80) != 0) ((b0 and 0x7F) shl 8) or (axml[pos++].toInt() and 0xFF) else b0
                String(axml, pos, len, Charsets.UTF_8)
            } else {
                val w0 = readU16LE(axml, pos)
                pos += 2
                val len = if ((w0 and 0x8000) != 0) {
                    val w1 = readU16LE(axml, pos)
                    pos += 2
                    ((w0 and 0x7FFF) shl 16) or w1
                } else {
                    w0
                }
                String(CharArray(len) { idx -> readU16LE(axml, pos + idx * 2).toChar() })
            }
        }
    }

    private fun readU16LE(bytes: ByteArray, offset: Int): Int =
        (bytes[offset].toInt() and 0xFF) or ((bytes[offset + 1].toInt() and 0xFF) shl 8)

    private fun readU32LE(bytes: ByteArray, offset: Int): Int =
        (bytes[offset].toInt() and 0xFF) or
            ((bytes[offset + 1].toInt() and 0xFF) shl 8) or
            ((bytes[offset + 2].toInt() and 0xFF) shl 16) or
            ((bytes[offset + 3].toInt() and 0xFF) shl 24)

    private fun writeU16LE(out: ByteArrayOutputStream, v: Int) {
        out.write(v and 0xFF)
        out.write((v ushr 8) and 0xFF)
    }

    private fun writeU32LE(out: ByteArrayOutputStream, v: Int) {
        out.write(v and 0xFF)
        out.write((v ushr 8) and 0xFF)
        out.write((v ushr 16) and 0xFF)
        out.write((v ushr 24) and 0xFF)
    }
}
