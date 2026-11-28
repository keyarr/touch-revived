package dev.airtouch64.engine

import java.io.File

fun main(args: Array<String>) {
    val input = File(args[0]).readBytes()
    val doAbc = Swf.tags(input).single { it.type == 82 }.payload
    var start = 4
    while (doAbc[start] != 0.toByte()) start++
    start++
    val abc = AbcFile.parse(doAbc.copyOfRange(start, doAbc.size))

    fun publicQName(name: String): Int = abc.multinameIndices(name).single { index ->
        val ns = abc.namespaceIndex(index) ?: return@single false
        abc.namespaceInfo(ns)?.let { it.kind == 0x16 && it.name.isEmpty() } == true
    }

    val method = abc.findMethods("com.adobe.ttpixel.editor.tool::TTPaintTool", "finalizeWork").single()
    val code = abc.methodCode(method.methodIndex)!!
    check(code.last() == 0x47.toByte()) { "finalizeWork does not end with returnvoid" }
    val model = publicQName("model")
    val layerManager = publicQName("layerManager")
    val currentLayer = publicQName("currentLayer")
    val didChange = publicQName("bitmapDataDidChange")
    val inserted = byteArrayOf(0xD0.toByte(), 0x66) + encodeU30Temp(model) +
        byteArrayOf(0x66) + encodeU30Temp(layerManager) +
        byteArrayOf(0x66) + encodeU30Temp(currentLayer) +
        byteArrayOf(0x4F) + encodeU30Temp(didChange) + byteArrayOf(0)
    val patchedCode = code
    val patched = abc.replaceMethodCode(method.methodIndex, patchedCode).serialize()
    val output = Swf.replaceDoAbc(input, doAbc.copyOfRange(0, start) + patched)
    File(args[1]).writeBytes(output)
    println(PatchEngine.sha256(output))
}

private fun encodeU30Temp(value: Int): ByteArray {
    val out = java.io.ByteArrayOutputStream()
    var v = value
    while (v > 0x7F) {
        out.write((v and 0x7F) or 0x80)
        v = v ushr 7
    }
    out.write(v)
    return out.toByteArray()
}
