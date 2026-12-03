package dev.touchrevived.engine

import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import org.apache.commons.compress.compressors.bzip2.BZip2CompressorOutputStream
import org.junit.jupiter.api.Assumptions.assumeTrue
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
import kotlin.test.assertFailsWith
import kotlin.test.assertTrue

class PatchEngineModsTest {
    private val json = Json
    private val swfEntry = "assets/TTPixel.swf"
    private val licenseEntry = "assets/META-INF/AIR/license.txt"
    private val licenseBundlePath = "license/license.txt"

    @Test
    fun emitsOptionalModsMessageForSelectedCombination() {
        val path = System.getenv("AT64_MOD_SWF")
        assumeTrue(!path.isNullOrBlank())
        val swf = File(path!!).readBytes()
        val directory = kotlin.io.path.createTempDirectory("at64-mods-").toFile()
        try {
            val source = File(directory, "source.apk")
            createSource(source, swf)
            val sourceSpec = SourceSpec(
                listOf(PatchEngine.sha256(source)),
                listOf(swfEntry, "assets/CABConfig.xml"),
                swfEntry,
            )
            val manifest = BundleManifest(
                formatVersion = 2,
                name = "mods-test",
                version = "1",
                source = sourceSpec,
                swf = SwfPatch(
                    patch = "patches/swf.bdf",
                    sourceSha256 = PatchEngine.sha256(swf),
                    resultSha256 = PatchEngine.sha256(swf),
                ),
            )
            val entries = mapOf(
                "patches/swf.bdf" to identitySwfPatch(swf),
                "shell/AndroidManifest.xml" to "manifest".encodeToByteArray(),
            )
            val bundle = writeBundle(directory, source, manifest, entries)
            val identity = SigningStore.loadOrCreate(File(directory, "keys"))
            val messages = mutableListOf<PatchEvent.Message>()
            PatchEngine(File(directory, "workspace")).patch(
                source,
                bundle,
                File(directory, "out.apk"),
                identity,
                mods = ModSelection(canvasImport = true, maxZoom = true),
            ) { event ->
                if (event is PatchEvent.Message) messages += event
            }
            assertTrue(
                messages.any {
                    it.code == LogCode.MODS_APPLIED &&
                        it.args == listOf(ModOption.CANVAS_IMPORT.id, ModOption.MAX_ZOOM.id)
                },
                "Expected the optional mods event, got $messages",
            )
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun rejectsModsWhenBundleHasPinnedLicense() {
        val path = System.getenv("AT64_MOD_SWF")
        assumeTrue(!path.isNullOrBlank())
        val swf = File(path!!).readBytes()
        val directory = kotlin.io.path.createTempDirectory("at64-mods-license-").toFile()
        try {
            val source = File(directory, "source.apk")
            createSource(source, swf)
            val sourceSpec = SourceSpec(
                listOf(PatchEngine.sha256(source)),
                listOf(swfEntry, "assets/CABConfig.xml"),
                swfEntry,
            )
            val licenseBytes = "LIC-test".encodeToByteArray()
            val manifest = BundleManifest(
                formatVersion = 2,
                name = "mods-license-test",
                version = "1",
                source = sourceSpec,
                swf = SwfPatch(
                    patch = "patches/swf.bdf",
                    sourceSha256 = PatchEngine.sha256(swf),
                    resultSha256 = PatchEngine.sha256(swf),
                ),
                airLicense = AirLicense(licenseEntry, licenseBundlePath, PatchEngine.sha256(licenseBytes)),
            )
            val entries = mapOf(
                "patches/swf.bdf" to identitySwfPatch(swf),
                "shell/AndroidManifest.xml" to "manifest".encodeToByteArray(),
                "shell/$licenseEntry" to licenseBytes,
                licenseBundlePath to licenseBytes,
            )
            val bundle = writeBundle(directory, source, manifest, entries)
            val identity = SigningStore.loadOrCreate(File(directory, "keys"))
            val error = assertFailsWith<ModsWithoutLicenseException> {
                PatchEngine(File(directory, "workspace")).patch(
                    source,
                    bundle,
                    File(directory, "out.apk"),
                    identity,
                    mods = ModSelection(canvasImport = true, maxZoom = true),
                ) { }
            }
            assertTrue(error.message.orEmpty().contains("licença AIR"))
            assertTrue(!File(directory, "out.apk").exists())
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun usesMappedAirLicenseForSelectedModsCombination() {
        val path = System.getenv("AT64_MOD_SWF")
        assumeTrue(!path.isNullOrBlank())
        val swf = File(path!!).readBytes()
        val selection = ModSelection(canvasImport = true, maxZoom = true)
        val moddedSwf = SwfTransformations.applyMods(swf, selection)
        val moddedSwfSha256 = PatchEngine.sha256(moddedSwf)
        val directory = kotlin.io.path.createTempDirectory("at64-mods-mapped-license-").toFile()
        try {
            val source = File(directory, "source.apk")
            createSource(source, swf)
            val sourceSpec = SourceSpec(
                listOf(PatchEngine.sha256(source)),
                listOf(swfEntry, "assets/CABConfig.xml"),
                swfEntry,
            )
            val baseLicense = "LIC-base".encodeToByteArray()
            val modLicense = "LIC-mod-canvas-maxzoom".encodeToByteArray()
            val modLicenseBundlePath = "license/license-mod.txt"
            val manifest = BundleManifest(
                formatVersion = 2,
                name = "mods-mapped-license-test",
                version = "1",
                source = sourceSpec,
                swf = SwfPatch(
                    patch = "patches/swf.bdf",
                    sourceSha256 = PatchEngine.sha256(swf),
                    resultSha256 = PatchEngine.sha256(swf),
                ),
                airLicense = AirLicense(licenseEntry, licenseBundlePath, PatchEngine.sha256(baseLicense)),
                airLicenses = mapOf(
                    moddedSwfSha256 to AirLicense(licenseEntry, modLicenseBundlePath, PatchEngine.sha256(modLicense)),
                ),
            )
            val entries = mapOf(
                "patches/swf.bdf" to identitySwfPatch(swf),
                "shell/AndroidManifest.xml" to "manifest".encodeToByteArray(),
                "shell/$licenseEntry" to baseLicense,
                licenseBundlePath to baseLicense,
                modLicenseBundlePath to modLicense,
            )
            val bundle = writeBundle(directory, source, manifest, entries)
            val identity = SigningStore.loadOrCreate(File(directory, "keys"))
            val outApk = File(directory, "out.apk")
            PatchEngine(File(directory, "workspace")).patch(
                source,
                bundle,
                outApk,
                identity,
                mods = selection,
            ) { }
            val actualLicense = ZipFile(outApk).use { apk ->
                val entry = apk.getEntry(licenseEntry)
                check(entry != null) { "AIR license missing from patched APK" }
                apk.getInputStream(entry).use { it.readBytes() }
            }
            assertTrue(actualLicense.contentEquals(modLicense))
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
