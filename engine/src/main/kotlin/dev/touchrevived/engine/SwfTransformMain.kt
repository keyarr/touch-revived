package dev.touchrevived.engine

import java.io.File
import java.security.MessageDigest

fun main(args: Array<String>) {
    require(args.size in 2..3) { "usage: transform-swf <input.swf> <output.swf> [mode]" }
    val source = File(args[0]).readBytes()
    val mode = args.getOrElse(2) { "local-transform-v1" }
    val output = when {
        mode == "local-transform-v1" -> SwfTransformations.patchStartupSyncBrushAndPaint(source)
        mode == "local-transform-v2" -> SwfTransformations.patchStartupSyncBrushPaintAndResize(source)
        mode == "initial-resize" -> SwfTransformations.patchInitialResizeDispatch(source)
        mode.startsWith("mods:") -> {
            val tokens = mode.removePrefix("mods:").split(',').filter { it.isNotEmpty() }
            require(tokens.isNotEmpty()) { "Unsupported SWF transform mode: $mode" }
            var selection = ModSelection.NONE
            for (token in tokens) {
                selection = when (token) {
                    "canvasImport" -> selection.copy(canvasImport = true)
                    "moreLayers4k" -> selection.copy(moreLayers4k = true)
                    "maxZoom" -> selection.copy(maxZoom = true)
                    else -> throw IllegalArgumentException("Unsupported SWF mod token: $token")
                }
            }
            SwfTransformations.applyMods(source, selection)
        }
        else -> throw IllegalArgumentException("Unsupported SWF transform mode: $mode")
    }
    File(args[1]).apply {
        parentFile?.mkdirs()
        writeBytes(output)
    }
    val hash = MessageDigest.getInstance("SHA-256").digest(output)
        .joinToString("") { "%02x".format(it) }
    println(hash)
}
