package dev.touchrevived.app

import android.content.Context
import androidx.annotation.PluralsRes
import androidx.annotation.StringRes
import dev.touchrevived.engine.LogCode
import dev.touchrevived.engine.ModOption
import dev.touchrevived.engine.PatchErrorCode
import dev.touchrevived.engine.PatchException

/**
 * A log line in both forms: [text] for the device language, [technical] for the diagnostic export,
 * which stays English so reports from different languages remain comparable.
 */
internal data class LogEntry(val text: String, val technical: String)

internal fun logEntry(context: Context, code: LogCode, args: List<String>): LogEntry =
    LogEntry(logText(context, code, args), code.renderEnglish(args))

internal fun logText(context: Context, code: LogCode, args: List<String>): String = when (code) {
    LogCode.SOURCE_VERIFIED -> context.getString(R.string.log_source_verified, args[0])
    LogCode.MODS_APPLIED ->
        context.getString(R.string.log_mods_applied, args.joinToString(", ") { modLabel(context, it) })
    LogCode.SWF_OUTPUT -> context.getString(R.string.log_swf_output, args[0])
    LogCode.DEX_OPTION -> context.getString(R.string.log_dex_option, dexOptionLabel(context, args[0]))
    LogCode.DEX_PATCHED -> quantity(context, R.plurals.log_dex_patched, args[0])
    LogCode.RESOURCES -> quantity(context, R.plurals.log_resources, args[0])
    LogCode.PACKAGE_RENAMED -> context.getString(R.string.log_package_renamed, args[0], args[1])
    LogCode.APK_ASSEMBLED -> context.getString(R.string.log_apk_assembled, args[0], args[1])
    LogCode.SIGNED -> quantity(context, R.plurals.log_signed, args[0])
}

internal fun errorText(context: Context, error: Throwable): String =
    context.getString(errorRes(error))

private fun errorRes(error: Throwable): Int =
    when ((error as? PatchException)?.code ?: PatchErrorCode.UNKNOWN) {
        PatchErrorCode.SOURCE_UNSUPPORTED -> R.string.error_source_unsupported
        PatchErrorCode.SOURCE_MISSING_ENTRIES -> R.string.error_source_missing_entries
        PatchErrorCode.BUNDLE_INVALID -> R.string.error_bundle_invalid
        PatchErrorCode.AIR_LICENSE_MISMATCH -> R.string.error_air_license
        PatchErrorCode.DEX_HASH_MISMATCH -> R.string.error_dex_hash
        PatchErrorCode.RESOURCE_MISMATCH -> R.string.error_resource_mismatch
        PatchErrorCode.ASSEMBLE_FAILED -> R.string.error_assemble_failed
        PatchErrorCode.SIGN_FAILED -> R.string.error_sign_failed
        PatchErrorCode.UNKNOWN -> R.string.unknown_failure
    }

/** English, code first: the payload users paste into bug reports. */
internal fun patchDiagnostic(label: String, error: Throwable, entries: List<LogEntry>): String = buildString {
    appendLine(label)
    appendLine("error: ${(error as? PatchException)?.code ?: PatchErrorCode.UNKNOWN}")
    error.message?.takeIf(String::isNotBlank)?.let { appendLine("detail: $it") }
    entries.forEach { appendLine(it.technical) }
}

private fun modLabel(context: Context, id: String): String = when (id) {
    ModOption.CANVAS_IMPORT.id -> context.getString(R.string.mod_canvas_import)
    ModOption.MORE_LAYERS_4K.id -> context.getString(R.string.mod_more_layers_4k)
    ModOption.MAX_ZOOM.id -> context.getString(R.string.mod_max_zoom)
    else -> id
}

private fun dexOptionLabel(context: Context, id: String): String = when (id) {
    "avoid_cutout" -> context.getString(R.string.dex_option_avoid_cutout)
    else -> id
}

internal fun stepTitleRes(id: String): Int? = when (id) {
    "validate" -> R.string.step_validate
    "swf" -> R.string.step_swf
    "dex" -> R.string.step_dex
    "resources" -> R.string.step_resources
    "assemble" -> R.string.step_assemble
    "sign" -> R.string.step_sign
    else -> null
}

internal fun stepDescriptionRes(id: String): Int? = when (id) {
    "validate" -> R.string.step_validate_description
    "swf" -> R.string.step_swf_description
    "dex" -> R.string.step_dex_description
    "resources" -> R.string.step_resources_description
    "assemble" -> R.string.step_assemble_description
    "sign" -> R.string.step_sign_description
    else -> null
}

private fun quantity(context: Context, @PluralsRes id: Int, raw: String): String {
    val count = raw.toIntOrNull() ?: 0
    return context.resources.getQuantityString(id, count, count)
}
