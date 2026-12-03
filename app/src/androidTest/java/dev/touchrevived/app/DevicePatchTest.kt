package dev.touchrevived.app

import android.os.Debug
import android.os.SystemClock
import android.util.Log
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import dev.touchrevived.engine.ApkSigning
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File
import java.util.zip.ZipFile
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicLong

@RunWith(AndroidJUnit4::class)
class DevicePatchTest {

    @Test
    fun testFullPatchPipelineOnDevice() {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val repo = PatchRepository(context)

        // 1. Use the embedded audited bundle
        val bundle = repo.loadSavedBundles().first { it.header.name == "PS Touch Revived ARM64" }
        assertEquals("PS Touch Revived ARM64", bundle.header.name)

        // 2. Exercise BouncyCastle certificate generation and KeyStore on Android
        val identity = repo.identity()
        assertTrue(identity.sha256Fingerprint.isNotEmpty())

        // 3. Source APK
        val localSource = File(context.cacheDir, "test-source.apk")
        if (!localSource.isFile || localSource.length() == 0L) {
            val uiAutomation = InstrumentationRegistry.getInstrumentation().uiAutomation
            val pfd = uiAutomation.executeShellCommand("cat /data/local/tmp/pstouch-source.apk")
            java.io.FileInputStream(pfd.fileDescriptor).use { input ->
                localSource.outputStream().use { output -> input.copyTo(output) }
            }
            pfd.close()
        }
        assertTrue("Source APK must exist and be non-empty", localSource.isFile && localSource.length() > 0)

        val inspection = repo.inspect(localSource, bundle.header)
        assertTrue("Source APK must be supported", inspection.supported)

        // 4. Run patching on device
        val events = mutableListOf<String>()
        val sampling = AtomicBoolean(true)
        val peakPssKb = AtomicLong(Debug.getPss())
        val sampler = Thread {
            while (sampling.get()) {
                peakPssKb.updateAndGet { maxOf(it, Debug.getPss()) }
                Thread.sleep(50)
            }
        }
        sampler.start()
        val startedAt = SystemClock.elapsedRealtime()
        val result = try {
            repo.patch(localSource, bundle.file, identity) { event -> events += event.toString() }
        } finally {
            sampling.set(false)
            sampler.join()
        }
        Log.i("DevicePatchTest", "patch_ms=${SystemClock.elapsedRealtime() - startedAt} peak_pss_kb=${peakPssKb.get()}")

        assertTrue("Output APK must exist", result.output.isFile)
        assertEquals(353, result.entries)
        ZipFile(result.output).use { apk ->
            val swfHash = apk.getInputStream(apk.getEntry("assets/TTPixel.swf")).use { input ->
                dev.touchrevived.engine.PatchEngine.sha256(input.readBytes())
            }
            assertEquals("7af9b0b195c20c1aa3b9790f3d203dfa0af2fb39acc4164207ab8fb7af7ed830", swfHash)
            val license = apk.getInputStream(apk.getEntry("assets/META-INF/AIR/license.txt")).use { input ->
                dev.touchrevived.engine.PatchEngine.sha256(input.readBytes())
            }
            val manifest = dev.touchrevived.engine.BundleCrypto.decryptEntries(bundle.file, localSource).first
            assertEquals(manifest.airLicense?.sha256, license)
        }

        // 5. Verify signature on device
        val certs = ApkSigning.verify(result.output)
        assertEquals(1, certs.size)

        // Copy out to cache/patched-on-device.apk so we can inspect it
        val exported = File(context.cacheDir, "patched-on-device.apk")
        result.output.inputStream().use { input ->
            exported.outputStream().use { output -> input.copyTo(output) }
        }
        println("Patched APK written to ${exported.absolutePath}, size=${exported.length()}")
    }

    @Test
    fun test177BundleSelectionAndRotationOutput() {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val repo = PatchRepository(context)

        val localSource = File(context.cacheDir, "test-source-177.apk")
        if (!localSource.isFile || localSource.length() == 0L) {
            val uiAutomation = InstrumentationRegistry.getInstrumentation().uiAutomation
            val pfd = uiAutomation.executeShellCommand("cat /data/local/tmp/pstouch177-source.apk")
            java.io.FileInputStream(pfd.fileDescriptor).use { input ->
                localSource.outputStream().use { output -> input.copyTo(output) }
            }
            pfd.close()
        }
        assertTrue("Source APK must exist and be non-empty", localSource.isFile && localSource.length() > 0)

        val bundle = requireNotNull(repo.selectBundle(localSource, repo.loadSavedBundles()))
        assertEquals("Ps Touch 1.7.7 Landscape ARM64", bundle.header.name)
        assertTrue("Source APK must be supported", repo.inspect(localSource, bundle.header).supported)

        val result = repo.patch(localSource, bundle.file, repo.identity()) { }
        assertEquals(443, result.entries)
        ZipFile(result.output).use { apk ->
            val descriptor = apk.getInputStream(apk.getEntry("assets/META-INF/AIR/application.xml")).use { input ->
                input.readBytes().decodeToString()
            }
            assertTrue("Output must keep the landscape aspect ratio so the AIR license stays valid", descriptor.contains("<aspectRatio>landscape</aspectRatio>"))
            assertTrue("Output must keep auto orientation disabled so the AIR license stays valid", descriptor.contains("<autoOrients>false</autoOrients>"))
            assertTrue("Output must keep fullscreen enabled", descriptor.contains("<fullScreen>true</fullScreen>"))
            val swfHash = apk.getInputStream(apk.getEntry("assets/TTPixel.swf")).use { input ->
                dev.touchrevived.engine.PatchEngine.sha256(input.readBytes())
            }
            assertEquals("fd852be255683529c076dfaa77c46d4fd090fef3777129bb792f7cc1b41d7664", swfHash)
            val license = apk.getInputStream(apk.getEntry("assets/META-INF/AIR/license.txt")).use { input ->
                dev.touchrevived.engine.PatchEngine.sha256(input.readBytes())
            }
            val manifest = dev.touchrevived.engine.BundleCrypto.decryptEntries(bundle.file, localSource).first
            assertEquals(manifest.airLicense?.sha256, license)
            assertEquals("aecc7b3a09496a2c972b4a1bdaeff5e1315ab538bad17587a940e63fc817af7c", license)
        }
    }
}
