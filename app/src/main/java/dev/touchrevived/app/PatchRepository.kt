package dev.touchrevived.app

import android.content.Context
import android.net.Uri
import android.provider.OpenableColumns
import dev.touchrevived.engine.BundleHeader
import dev.touchrevived.engine.DexPatchVariant
import dev.touchrevived.engine.ModSelection
import dev.touchrevived.engine.PatchEngine
import dev.touchrevived.engine.PatchEvent
import dev.touchrevived.engine.PatchResult
import dev.touchrevived.engine.SigningIdentity
import dev.touchrevived.engine.SigningStore
import dev.touchrevived.engine.SourceInspection
import java.io.File
import java.security.MessageDigest

private data class CutoutVariantSpec(
    val asset: String,
    val deltaSha256: String,
    val inputSha256: String,
    val outputSha256: String,
)

class PatchRepository(private val context: Context) {
    private val engine = PatchEngine(File(context.cacheDir, "engine"))
    private val bundles = listOf("bundle.at64" to "bundle-1.3.7.at64", "bundle-1.7.7.at64" to "bundle-1.7.7.at64")
    private val cutoutVariants = mapOf(
        "bundle-1.3.7.at64" to CutoutVariantSpec(
            "dex-cutout-never-137.bsdiff",
            "8c184827724bd0c75bd1b110ff7fa664fffe0385772893c7f00edb08d4cb43a0",
            "e6f570a9d885e00ea228e959cfae3b073e7fd317c82ed8dcc839e846d31878ad",
            "e29a3824b6336bd1290799827fedabf2b261d20959af2e0b9df10d6293a5a40a",
        ),
        "bundle-1.7.7.at64" to CutoutVariantSpec(
            "dex-cutout-never-177.bsdiff",
            "cb430faaeed01a54d8aaed885e77f7ff68f9a80bed056bdf8ab8da0f1aa0ef1f",
            "4840abd587ef6e0a7973e4af904535831f096b9cea951e3834b2920d741e55a4",
            "63747f77ef37126ef08cc13f6bcc3f0008317b7cbbd86684e7aad3cc10bf5b4a",
        ),
    )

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

    fun cutoutVariantFor(bundle: File): DexPatchVariant {
        val spec = cutoutVariants[bundle.name] ?: error("Unsupported bundle for cutout option: ${bundle.name}")
        val delta = context.assets.open(spec.asset).use { it.readBytes() }
        val sha256 = MessageDigest.getInstance("SHA-256").digest(delta).joinToString("") { "%02x".format(it) }
        check(sha256 == spec.deltaSha256) { "Cutout delta hash mismatch for ${bundle.name}" }
        return DexPatchVariant("classes.dex", delta, spec.inputSha256, spec.outputSha256, spec.deltaSha256, "avoid_cutout")
    }

    fun patch(
        source: File,
        bundle: File,
        identity: SigningIdentity,
        mods: ModSelection = ModSelection.NONE,
        avoidCutout: Boolean = false,
        onEvent: (PatchEvent) -> Unit,
    ): PatchResult {
        val dir = File(context.filesDir, "patched").apply { mkdirs() }
        val stamp = java.text.SimpleDateFormat("yyyyMMdd-HHmmss", java.util.Locale.US).format(java.util.Date())
        val dexVariant = if (avoidCutout) cutoutVariantFor(bundle) else null
        return engine.patch(
            source,
            bundle,
            File(dir, "ps-touch-revived-$stamp.apk"),
            identity,
            mods = mods,
            dexVariant = dexVariant,
            onEvent = onEvent,
        )
    }
}
