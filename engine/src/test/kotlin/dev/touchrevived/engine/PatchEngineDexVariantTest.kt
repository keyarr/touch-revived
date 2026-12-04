package dev.touchrevived.engine

import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import org.junit.jupiter.api.Assumptions.assumeTrue
import java.io.ByteArrayOutputStream
import java.io.DataOutputStream
import java.io.File
import java.nio.ByteBuffer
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
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class PatchEngineDexVariantTest {
    companion object {
        private const val LABEL = "avoid_cutout"
    }

    private data class Spec(
        val inputSha256: String,
        val defaultOutputSha256: String,
        val variantOutputSha256: String,
        val deltaSha256: String,
    )

    private data class Fixture(
        val source: File,
        val bundle: File,
        val delta: ByteArray,
        val spec: Spec,
        val workspace: File,
    )

    private val specs = mapOf(
        "bundle.at64" to Spec(
            "e6f570a9d885e00ea228e959cfae3b073e7fd317c82ed8dcc839e846d31878ad",
            "722ff4f612d9ffc14bc9f52f2764cfedbe7fb496b99790e07a392e5b45b50373",
            "e29a3824b6336bd1290799827fedabf2b261d20959af2e0b9df10d6293a5a40a",
            "8c184827724bd0c75bd1b110ff7fa664fffe0385772893c7f00edb08d4cb43a0",
        ),
        "bundle-1.7.7.at64" to Spec(
            "4840abd587ef6e0a7973e4af904535831f096b9cea951e3834b2920d741e55a4",
            "b2361ad620a286e41568c0eb3b04661208299867507cb2fcfab731eef93fee0e",
            "63747f77ef37126ef08cc13f6bcc3f0008317b7cbbd86684e7aad3cc10bf5b4a",
            "cb430faaeed01a54d8aaed885e77f7ff68f9a80bed056bdf8ab8da0f1aa0ef1f",
        ),
    )

    private fun fixture(): Fixture {
        val bundlePath = System.getenv("AT64_CUTOUT_BUNDLE")
        val sourcePath = System.getenv("AT64_CUTOUT_SOURCE")
        val deltaPath = System.getenv("AT64_CUTOUT_DELTA")
        assumeTrue(!bundlePath.isNullOrBlank(), "AT64_CUTOUT_BUNDLE is not set")
        assumeTrue(!sourcePath.isNullOrBlank(), "AT64_CUTOUT_SOURCE is not set")
        assumeTrue(!deltaPath.isNullOrBlank(), "AT64_CUTOUT_DELTA is not set")
        val bundle = File(bundlePath!!)
        val source = File(sourcePath!!)
        val delta = File(deltaPath!!).readBytes()
        val spec = specs[bundle.name] ?: throw IllegalArgumentException("No pinned hashes for ${bundle.name}")
        assertEquals(spec.deltaSha256, PatchEngine.sha256(delta), "Cutout delta does not match its pinned hash")
        val workspace = kotlin.io.path.createTempDirectory("at64-cutout-").toFile()
        return Fixture(source, bundle, delta, spec, workspace)
    }

    private fun variant(fixture: Fixture): DexPatchVariant = DexPatchVariant(
        entry = "classes.dex",
        delta = fixture.delta,
        inputSha256 = fixture.spec.inputSha256,
        outputSha256 = fixture.spec.variantOutputSha256,
        deltaSha256 = fixture.spec.deltaSha256,
        optionId = LABEL,
    )

    private fun runPatch(
        fixture: Fixture,
        dexVariant: DexPatchVariant?,
        bundle: File = fixture.bundle,
    ): Pair<PatchResult, List<PatchEvent.Message>> {
        val messages = mutableListOf<PatchEvent.Message>()
        val result = PatchEngine(fixture.workspace).patch(
            fixture.source,
            bundle,
            File(fixture.workspace, "out.apk"),
            SigningStore.loadOrCreate(File(fixture.workspace, "keys")),
            dexVariant = dexVariant,
        ) { event ->
            if (event is PatchEvent.Message) messages += event
        }
        return result to messages
    }

    private fun bundleWithoutDexPatches(fixture: Fixture): File {
        val json = Json
        val (manifest, entries) = BundleCrypto.decryptEntries(fixture.bundle, fixture.source)
        val updated = manifest.copy(dexPatches = emptyList())
        val headerBytes = json.encodeToString(
            BundleHeader(updated.formatVersion + 1, updated.name, updated.version, updated.source, updated.steps),
        ).encodeToByteArray()
        val zipBytes = ByteArrayOutputStream().use { buffer ->
            ZipOutputStream(buffer).use { zip ->
                for ((name, data) in entries) {
                    val bytes = if (name == "manifest.json") json.encodeToString(updated).encodeToByteArray() else data
                    zip.putNextEntry(ZipEntry(name))
                    zip.write(bytes)
                    zip.closeEntry()
                }
            }
            buffer.toByteArray()
        }
        val salt = ByteArray(16) { it.toByte() }
        val iv = ByteArray(12) { (it + 16).toByte() }
        val digest = MessageDigest.getInstance("SHA-512")
        ZipFile(fixture.source).use { zip ->
            for (name in listOf(updated.source.swfEntry, "assets/CABConfig.xml", "classes.dex")) {
                val data = zip.getInputStream(zip.getEntry(name)).use { it.readBytes() }
                digest.update(ByteBuffer.allocate(8).putLong(data.size.toLong()).array())
                digest.update(data)
            }
        }
        val password = digest.digest().joinToString("") { "%02x".format(it) }.toCharArray()
        val spec = PBEKeySpec(password, salt, 120_000, 256)
        val key = SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256").generateSecret(spec).encoded
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, SecretKeySpec(key, "AES"), GCMParameterSpec(128, iv))
        cipher.updateAAD(headerBytes)
        val bundle = File(fixture.workspace, "no-dex.at64")
        DataOutputStream(bundle.outputStream()).use { out ->
            out.write("AT64".encodeToByteArray())
            out.writeInt(updated.formatVersion + 1)
            out.write(salt)
            out.write(iv)
            out.writeInt(headerBytes.size)
            out.write(headerBytes)
            out.write(cipher.doFinal(zipBytes))
        }
        return bundle
    }

    private fun dexSha256(result: PatchResult): String = ZipFile(result.output).use { zip ->
        zip.getInputStream(zip.getEntry("classes.dex")).use { PatchEngine.sha256(it.readBytes()) }
    }

    @Test
    fun defaultPatchKeepsDefaultDexHashAndOmitsOptionMessage() {
        val fixture = fixture()
        try {
            val (result, messages) = runPatch(fixture, null)
            assertEquals(fixture.spec.defaultOutputSha256, dexSha256(result))
            assertFalse(messages.any { it.code == LogCode.DEX_OPTION })
        } finally {
            fixture.workspace.deleteRecursively()
        }
    }

    @Test
    fun variantPatchSwitchesDexHashAndEmitsOptionMessage() {
        val fixture = fixture()
        try {
            val (result, messages) = runPatch(fixture, variant(fixture))
            assertEquals(fixture.spec.variantOutputSha256, dexSha256(result))
            assertTrue(
                messages.any { it.code == LogCode.DEX_OPTION && it.args == listOf(LABEL) },
                "Messages: $messages",
            )
        } finally {
            fixture.workspace.deleteRecursively()
        }
    }

    @Test
    fun variantInputHashMismatchFailsTheRun() {
        val fixture = fixture()
        try {
            val bad = variant(fixture).copy(inputSha256 = "0".repeat(64))
            val error = assertFailsWith<IllegalStateException> { runPatch(fixture, bad) }
            assertTrue(error.message!!.contains("input hash mismatch"), error.message)
        } finally {
            fixture.workspace.deleteRecursively()
        }
    }

    @Test
    fun corruptedVariantDeltaFailsTheRun() {
        val fixture = fixture()
        try {
            val delta = fixture.delta.copyOf()
            delta[delta.lastIndex] = (delta[delta.lastIndex].toInt() xor 0xFF).toByte()
            val bad = DexPatchVariant(
                "classes.dex", delta, fixture.spec.inputSha256,
                fixture.spec.variantOutputSha256, fixture.spec.deltaSha256, LABEL,
            )
            val error = assertFailsWith<IllegalStateException> { runPatch(fixture, bad) }
            assertTrue(error.message!!.contains("delta hash mismatch"), error.message)
        } finally {
            fixture.workspace.deleteRecursively()
        }
    }

    @Test
    fun variantEntryMismatchFailsTheRun() {
        val fixture = fixture()
        try {
            val bad = variant(fixture).copy(entry = "classes2.dex")
            val error = assertFailsWith<IllegalStateException> { runPatch(fixture, bad) }
            assertTrue(error.message!!.contains("entry mismatch"), error.message)
        } finally {
            fixture.workspace.deleteRecursively()
        }
    }

    @Test
    fun variantOutputHashMismatchFailsTheRun() {
        val fixture = fixture()
        try {
            val bad = variant(fixture).copy(outputSha256 = "0".repeat(64))
            val error = assertFailsWith<IllegalStateException> { runPatch(fixture, bad) }
            assertTrue(error.message!!.contains("output hash mismatch"), error.message)
        } finally {
            fixture.workspace.deleteRecursively()
        }
    }

    @Test
    fun variantEntryNotInBundleFailsTheGuard() {
        val fixture = fixture()
        try {
            val bundle = bundleWithoutDexPatches(fixture)
            val error = assertFailsWith<IllegalStateException> { runPatch(fixture, variant(fixture), bundle) }
            assertTrue(error.message!!.contains("entry not found in bundle"), error.message)
        } finally {
            fixture.workspace.deleteRecursively()
        }
    }
}
