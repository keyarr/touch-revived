package dev.touchrevived.engine

import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import org.apache.commons.compress.compressors.bzip2.BZip2CompressorOutputStream
import java.io.ByteArrayOutputStream
import java.io.DataOutputStream
import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder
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
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertTrue

class PatchEngineLicenseTest {
    private val json = Json
    private val swfEntry = "assets/TTPixel.swf"
    private val licenseEntry = "assets/META-INF/AIR/license.txt"
    private val licenseBundlePath = "license/license.txt"
    private val bundleLicense = "LIC-test-license-from-bundle".encodeToByteArray()
    private val staleLicense = "LIC-stale-license-in-shell".encodeToByteArray()

    @Test
    fun replacesStaleShellLicenseWithBundleLicense() {
        val actual = patchedLicenseBytes()
        assertEquals(PatchEngine.sha256(bundleLicense), PatchEngine.sha256(actual))
        assertEquals(false, actual.contentEquals(staleLicense))
    }

    @Test
    fun rejectsBundleLicenseWithWrongSha256() {
        val error = assertFailsWith<IllegalStateException> {
            patchedLicenseBytes(licenseSha256 = "wrong")
        }
        assertTrue(error.message.orEmpty().contains("AIR license"))
    }

    @Test
    fun resolvesAirLicenseForMatchingSwfHashAndKeepsFallbackForUnmodded() {
        val baseLicense = AirLicense(licenseEntry, licenseBundlePath, "base-sha")
        val modLicense = AirLicense(licenseEntry, "license/mod.txt", "mod-sha")
        val manifest = BundleManifest(
            formatVersion = 2,
            name = "resolve-test",
            version = "1",
            source = SourceSpec(emptyList(), emptyList(), swfEntry),
            swf = SwfPatch(sourceSha256 = "src", resultSha256 = "unmodded-sha"),
            airLicense = baseLicense,
            airLicenses = mapOf("modded-sha" to modLicense),
        )
        assertEquals(modLicense, resolveAirLicense("modded-sha", manifest))
        assertEquals(baseLicense, resolveAirLicense("unmodded-sha", manifest))
        assertEquals(null, resolveAirLicense("unknown-sha", manifest))
    }

    private fun patchedLicenseBytes(licenseSha256: String = PatchEngine.sha256(bundleLicense)): ByteArray {
        val directory = kotlin.io.path.createTempDirectory("at64-license-").toFile()
        try {
            val source = File(directory, "source.apk")
            val swf = byteArrayOf(1, 2, 3, 4, 5)
            createSource(source, swf)
            val sourceSpec = SourceSpec(
                listOf(PatchEngine.sha256(source)),
                listOf(swfEntry, "assets/CABConfig.xml"),
                swfEntry,
            )
            val manifest = BundleManifest(
                formatVersion = 2,
                name = "license-test",
                version = "1",
                source = sourceSpec,
                swf = SwfPatch(
                    patch = "patches/swf.bdf",
                    sourceSha256 = PatchEngine.sha256(swf),
                    resultSha256 = PatchEngine.sha256(swf),
                ),
                airLicense = AirLicense(licenseEntry, licenseBundlePath, licenseSha256),
            )
            val entries = mapOf(
                "patches/swf.bdf" to identitySwfPatch(swf),
                "shell/classes.dex" to byteArrayOf(9, 8, 7),
                "shell/AndroidManifest.xml" to "manifest".encodeToByteArray(),
                "shell/$licenseEntry" to staleLicense,
                licenseBundlePath to bundleLicense,
            )
            val bundle = writeBundle(directory, source, manifest, entries)
            val engine = PatchEngine(File(directory, "workspace"))
            val identity = SigningStore.loadOrCreate(File(directory, "keys"))
            val output = engine.patch(source, bundle, File(directory, "out.apk"), identity, mods = ModSelection.NONE) { }.output
            return ZipFile(output).use { apk ->
                val swf = apk.getEntry(swfEntry)
                check(swf != null) { "SWF missing from patched APK" }
                val swfBytes = apk.getInputStream(swf).use { it.readBytes() }
                assertEquals(manifest.swf.resultSha256, PatchEngine.sha256(swfBytes))
                val entry = apk.getEntry(licenseEntry)
                check(entry != null) { "AIR license missing from patched APK" }
                apk.getInputStream(entry).use { it.readBytes() }
            }
        } finally {
            directory.deleteRecursively()
        }
    }

    private fun createSource(source: File, swf: ByteArray) {
        ZipOutputStream(source.outputStream()).use { zip ->
            for ((name, data) in listOf(
                swfEntry to swf,
                "assets/CABConfig.xml" to byteArrayOf(6),
                "classes.dex" to byteArrayOf(7),
            )) {
                zip.putNextEntry(ZipEntry(name))
                zip.write(data)
                zip.closeEntry()
            }
        }
    }

    private fun identitySwfPatch(old: ByteArray): ByteArray {
        val control = bzip2(
            ByteBuffer.allocate(24).order(ByteOrder.LITTLE_ENDIAN)
                .putLong(old.size.toLong()).putLong(0).putLong(0).array()
        )
        val diff = bzip2(ByteArray(old.size))
        val header = ByteBuffer.allocate(32).order(ByteOrder.LITTLE_ENDIAN)
            .put("BSDIFF40".toByteArray(Charsets.US_ASCII))
            .putLong(control.size.toLong())
            .putLong(diff.size.toLong())
            .putLong(old.size.toLong())
            .array()
        return header + control + diff
    }

    private fun bzip2(data: ByteArray): ByteArray = ByteArrayOutputStream().use { buffer ->
        BZip2CompressorOutputStream(buffer).use { it.write(data) }
        buffer.toByteArray()
    }

    private fun writeBundle(
        directory: File,
        source: File,
        manifest: BundleManifest,
        entries: Map<String, ByteArray>,
    ): File {
        val bundle = File(directory, "bundle.at64")
        val header = BundleHeader(3, manifest.name, manifest.version, manifest.source, manifest.steps)
        val headerBytes = json.encodeToString(header).encodeToByteArray()
        val zipBytes = ByteArrayOutputStream().also { bytes ->
            ZipOutputStream(bytes).use { zip ->
                for ((name, data) in listOf("manifest.json" to json.encodeToString(manifest).encodeToByteArray()) + entries.toList()) {
                    zip.putNextEntry(ZipEntry(name))
                    zip.write(data)
                    zip.closeEntry()
                }
            }
        }.toByteArray()
        val salt = ByteArray(16) { it.toByte() }
        val iv = ByteArray(12) { (it + 16).toByte() }
        val digest = MessageDigest.getInstance("SHA-512")
        ZipFile(source).use { apk ->
            for (name in listOf(manifest.source.swfEntry, "assets/CABConfig.xml", "classes.dex")) {
                val data = apk.getInputStream(apk.getEntry(name)).use { it.readBytes() }
                digest.update(ByteBuffer.allocate(8).putLong(data.size.toLong()).array())
                digest.update(data)
            }
        }
        val spec = PBEKeySpec(digest.digest().joinToString("") { "%02x".format(it) }.toCharArray(), salt, 120_000, 256)
        val key = SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256").generateSecret(spec).encoded
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, SecretKeySpec(key, "AES"), GCMParameterSpec(128, iv))
        cipher.updateAAD(headerBytes)
        DataOutputStream(bundle.outputStream()).use { out ->
            out.write("AT64".encodeToByteArray())
            out.writeInt(3)
            out.write(salt)
            out.write(iv)
            out.writeInt(headerBytes.size)
            out.write(headerBytes)
            out.write(cipher.doFinal(zipBytes))
        }
        return bundle
    }
}
