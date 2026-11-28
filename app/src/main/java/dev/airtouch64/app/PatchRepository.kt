package dev.airtouch64.app

import android.content.Context
import android.net.Uri
import android.provider.OpenableColumns
import dev.airtouch64.engine.BundleHeader
import dev.airtouch64.engine.PatchEngine
import dev.airtouch64.engine.PatchEvent
import dev.airtouch64.engine.PatchResult
import dev.airtouch64.engine.SigningIdentity
import dev.airtouch64.engine.SigningStore
import dev.airtouch64.engine.SourceInspection
import java.io.File
import java.security.MessageDigest

class PatchRepository(private val context: Context) {
    private val engine = PatchEngine(File(context.cacheDir, "engine"))
    private val bundles = listOf("bundle.at64" to "bundle-1.3.7.at64", "bundle-1.7.7.at64" to "bundle-1.7.7.at64")

    fun loadSavedBundles(): List<BundleSelection> {
        val dir = File(context.filesDir, "bundle").apply { mkdirs() }
        return bundles.map { (asset, name) ->
            val file = File(dir, name)
            context.assets.open(asset).use { input -> file.outputStream().use(input::copyTo) }
            val header = engine.readHeader(file)
            BundleSelection(file, header.name, header)
        }
    }

    fun selectBundle(source: File, bundles: List<BundleSelection>): BundleSelection? {
        val sha256 = MessageDigest.getInstance("SHA-256").digest(source.readBytes())
            .joinToString("") { "%02x".format(it) }
        return bundles.firstOrNull { sha256 in it.header.source.sha256 }
    }

    fun displayName(uri: Uri): String {
        context.contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use {
            if (it.moveToFirst()) it.getString(0)?.takeIf(String::isNotBlank)?.let { name -> return name }
        }
        return uri.lastPathSegment?.substringAfterLast('/') ?: "source.apk"
    }

    fun importSource(uri: Uri, name: String): File {
        val dir = File(context.cacheDir, "source").apply { mkdirs() }
        val target = File(dir, name.replace(Regex("[^A-Za-z0-9._-]"), "_").ifBlank { "source.apk" })
        context.contentResolver.openInputStream(uri)?.use { input -> target.outputStream().use(input::copyTo) }
            ?: error(context.getString(R.string.open_apk_failed))
        return target
    }

    fun inspect(source: File, header: BundleHeader): SourceInspection = engine.inspect(source, header)
    fun identity(): SigningIdentity = SigningStore.loadOrCreate(File(context.filesDir, "signing"))

    fun patch(source: File, bundle: File, identity: SigningIdentity, onEvent: (PatchEvent) -> Unit): PatchResult {
        val dir = File(context.filesDir, "patched").apply { mkdirs() }
        val stamp = java.text.SimpleDateFormat("yyyyMMdd-HHmmss", java.util.Locale.US).format(java.util.Date())
        return engine.patch(source, bundle, File(dir, "ps-touch-revived-$stamp.apk"), identity, onEvent = onEvent)
    }
}
