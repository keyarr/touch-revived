package dev.airtouch64.engine

import java.io.File
import java.security.MessageDigest

fun main(args: Array<String>) {
    require(args.size in 2..3) { "usage: transform-swf <input.swf> <output.swf> [mode]" }
    val source = File(args[0]).readBytes()
    val mode = args.getOrElse(2) { "local-transform-v1" }
    val output = when (mode) {
        "local-transform-v1" -> SwfTransformations.patchStartupSyncBrushAndPaint(source)
        "local-transform-v2" -> SwfTransformations.patchStartupSyncBrushPaintAndResize(source)
        "initial-resize" -> SwfTransformations.patchInitialResizeDispatch(source)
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
