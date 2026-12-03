package dev.touchrevived.engine

/**
 * The engine never carries user facing prose: it emits a stable [LogCode] plus arguments and the
 * app resolves that pair into the active language. Hashes, entry names, package names and counts
 * travel as arguments and are never translated.
 */
sealed interface PatchEvent {
    data class Step(val id: String, val state: State) : PatchEvent {
        enum class State { RUNNING, DONE, FAILED }
    }
    data class Message(val code: LogCode, val args: List<String> = emptyList()) : PatchEvent
    data class Progress(val done: Int, val total: Int) : PatchEvent
}

enum class LogCode {
    SOURCE_VERIFIED,
    MODS_APPLIED,
    SWF_OUTPUT,
    DEX_OPTION,
    DEX_PATCHED,
    RESOURCES,
    PACKAGE_RENAMED,
    APK_ASSEMBLED,
    SIGNED,
    ;

    /** Host runner output stays English so build evidence and logs remain comparable. */
    fun renderEnglish(args: List<String>): String = when (this) {
        SOURCE_VERIFIED -> "Source verified: ${args[0]}"
        MODS_APPLIED -> "Optional mods: ${args.joinToString(", ")}"
        SWF_OUTPUT -> "SWF: ${args[0]} KiB output"
        DEX_OPTION -> "Optional dex option: ${args[0]}"
        DEX_PATCHED -> "DEX: ${args[0]} file(s) patched"
        RESOURCES -> "Resources: ${args[0]} file(s)"
        PACKAGE_RENAMED -> "Package: ${args[0]} -> ${args[1]}"
        APK_ASSEMBLED -> "APK assembled: ${args[0]} MiB, ${args[1]} entries"
        SIGNED -> "Signed and verified (${args[0]} certificate(s))"
    }
}

enum class ModOption(val id: String) {
    CANVAS_IMPORT("canvas_import"),
    MORE_LAYERS_4K("more_layers_4k"),
    MAX_ZOOM("max_zoom"),
}

/** User facing failure classes; the app maps each code to a localized message. */
enum class PatchErrorCode {
    SOURCE_UNSUPPORTED,
    SOURCE_MISSING_ENTRIES,
    BUNDLE_INVALID,
    AIR_LICENSE_MISMATCH,
    DEX_HASH_MISMATCH,
    RESOURCE_MISMATCH,
    ASSEMBLE_FAILED,
    SIGN_FAILED,
    UNKNOWN,
}

/**
 * [detail] keeps the original technical text for diagnostics and bug reports; it is shown on the
 * device only through "copy diagnostic", never as the primary error message.
 */
open class PatchException(
    val code: PatchErrorCode,
    val detail: String?,
    cause: Throwable? = null,
) : IllegalStateException(detail, cause)

class ModsWithoutLicenseException(message: String) :
    PatchException(PatchErrorCode.AIR_LICENSE_MISMATCH, message)

/**
 * Re-throws typed failures untouched and wraps anything else in a [PatchException] carrying the
 * phase that failed, so the UI can name the step instead of printing a raw validator message.
 */
internal inline fun <T> classifyFailure(code: PatchErrorCode, block: () -> T): T =
    try {
        block()
    } catch (error: PatchException) {
        throw error
    } catch (error: Exception) {
        throw PatchException(code, error.message ?: error.toString(), error)
    }
