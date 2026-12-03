package dev.touchrevived.engine

import java.io.ByteArrayOutputStream

object ApkPackageRenamer {
    private const val RES_STRING_POOL_TYPE = 0x0001
    private const val RES_TABLE_TYPE = 0x0002
    private const val RES_XML_TYPE = 0x0003
    private const val RES_XML_START_ELEMENT_TYPE = 0x0102
    private const val RES_TABLE_PACKAGE_TYPE = 0x0200
    private const val TYPE_STRING = 0x03
    private const val SORTED_FLAG = 0x0001
    private const val UTF8_FLAG = 0x0100
    private const val ARSC_PACKAGE_NAME_SLOT_BYTES = 256
    private const val MAX_PACKAGE_UTF16_LENGTH = 127

    private val PACKAGE_REGEX = Regex("""^[a-zA-Z][a-zA-Z0-9_]*(\.[a-zA-Z][a-zA-Z0-9_]*)+$""")

    fun validatePackageName(packageName: String) {
        require(packageName.length <= MAX_PACKAGE_UTF16_LENGTH) {
            "Package name exceeds $MAX_PACKAGE_UTF16_LENGTH UTF-16 code units: ${packageName.length}"
        }
        require(PACKAGE_REGEX.matches(packageName)) {
            "Invalid Android package name: $packageName"
        }
    }

    fun renameManifest(manifestBytes: ByteArray, newPackage: String): Pair<String, ByteArray> {
        validatePackageName(newPackage)
        require(manifestBytes.size >= 8) { "Truncated AndroidManifest.xml" }
        require(readU16LE(manifestBytes, 0) == RES_XML_TYPE) { "Invalid AXML header type" }

        val xmlHeaderSize = readU16LE(manifestBytes, 2)
        val xmlFileSize = readU32LE(manifestBytes, 4)
        require(xmlHeaderSize >= 8 && xmlFileSize in xmlHeaderSize..manifestBytes.size) {
            "Invalid AXML header bounds"
        }

        val spOffset = xmlHeaderSize
        require(spOffset + 28 <= xmlFileSize) { "Missing AXML StringPool chunk" }
        require(readU16LE(manifestBytes, spOffset) == RES_STRING_POOL_TYPE) {
            "Expected StringPool chunk at offset $spOffset"
        }

        val spHeaderSize = readU16LE(manifestBytes, spOffset + 2)
        val spChunkSize = readU32LE(manifestBytes, spOffset + 4)
        val stringCount = readU32LE(manifestBytes, spOffset + 8)
        val flags = readU32LE(manifestBytes, spOffset + 16)
        val stringsStart = readU32LE(manifestBytes, spOffset + 20)
        val stylesStart = readU32LE(manifestBytes, spOffset + 24)
        val isUtf8 = (flags and UTF8_FLAG) != 0

        require(spHeaderSize >= 28 && spChunkSize >= spHeaderSize && spOffset + spChunkSize <= xmlFileSize) {
            "Invalid StringPool chunk bounds"
        }
        require(stringsStart in spHeaderSize..spChunkSize) {
            "Invalid StringPool stringsStart: $stringsStart"
        }
        if (stylesStart != 0) {
            require(stylesStart in stringsStart..spChunkSize) {
                "Invalid StringPool stylesStart: $stylesStart"
            }
        }
        require(spOffset + spHeaderSize + stringCount.toLong() * 4 <= spOffset + stringsStart) {
            "Invalid StringPool offset table"
        }

        val stringsDataEnd = spOffset + if (stylesStart != 0) stylesStart else spChunkSize
        val stringsDataLen = stringsDataEnd - (spOffset + stringsStart)
        val strings = MutableList(stringCount) { index ->
            val relOffset = readU32LE(manifestBytes, spOffset + spHeaderSize + index * 4)
            require(relOffset < stringsDataLen) {
                "StringPool offset out of bounds at index $index: $relOffset"
            }
            val strPos = spOffset + stringsStart + relOffset
            if (isUtf8) {
                decodeUtf8String(manifestBytes, strPos, stringsDataEnd)
            } else {
                decodeUtf16String(manifestBytes, strPos, stringsDataEnd)
            }
        }

        var manifestPackageIdx = -1
        val providerAuthorityIndices = mutableSetOf<Int>()
        val nonTargetStringIndices = mutableSetOf<Int>()

        var pos = spOffset + spChunkSize
        while (pos + 8 <= xmlFileSize) {
            val chunkType = readU16LE(manifestBytes, pos)
            val chunkHeaderSize = readU16LE(manifestBytes, pos + 2)
            val chunkSize = readU32LE(manifestBytes, pos + 4)
            require(chunkSize >= 8 && chunkHeaderSize >= 8 && pos + chunkSize <= xmlFileSize) {
                "Invalid AXML chunk at offset $pos"
            }
            if (chunkType == RES_XML_START_ELEMENT_TYPE) {
                val attrExt = pos + chunkHeaderSize
                require(attrExt + 14 <= pos + chunkSize) { "Truncated START_ELEMENT at $pos" }
                val elemNsIdx = readI32LE(manifestBytes, attrExt)
                val elemNameIdx = readI32LE(manifestBytes, attrExt + 4)
                val attrStart = readU16LE(manifestBytes, attrExt + 8)
                val attrSize = readU16LE(manifestBytes, attrExt + 10)
                val attrCount = readU16LE(manifestBytes, attrExt + 12)
                if (elemNsIdx in strings.indices) nonTargetStringIndices += elemNsIdx
                if (elemNameIdx in strings.indices) nonTargetStringIndices += elemNameIdx

                if (attrCount > 0) {
                    require(attrSize >= 20) { "Invalid AXML attribute size: $attrSize" }
                    require(attrExt + attrStart.toLong() + attrCount.toLong() * attrSize <= pos + chunkSize) {
                        "AXML attributes exceed chunk bounds at $pos"
                    }
                }
                val elemName = strings.getOrNull(elemNameIdx)
                for (i in 0 until attrCount) {
                    val attrOffset = attrExt + attrStart + i * attrSize
                    val attrNs = readI32LE(manifestBytes, attrOffset)
                    val attrNameIdx = readI32LE(manifestBytes, attrOffset + 4)
                    val rawValueIdx = readI32LE(manifestBytes, attrOffset + 8)
                    val valueType = manifestBytes[attrOffset + 15].toInt() and 0xFF
                    val valueIdx = readI32LE(manifestBytes, attrOffset + 16)

                    if (attrNs in strings.indices) nonTargetStringIndices += attrNs
                    if (attrNameIdx in strings.indices) nonTargetStringIndices += attrNameIdx

                    val attrName = strings.getOrNull(attrNameIdx)
                    val isManifestPackage = elemName == "manifest" && attrName == "package" && attrNs == -1
                    val isProviderAuthorities = elemName == "provider" && attrName == "authorities"

                    if (isManifestPackage && valueType == TYPE_STRING && valueIdx in strings.indices) {
                        require(manifestPackageIdx == -1) {
                            "Duplicate <manifest package> attribute in AndroidManifest.xml"
                        }
                        manifestPackageIdx = valueIdx
                    } else if (isProviderAuthorities && valueType == TYPE_STRING && valueIdx in strings.indices) {
                        providerAuthorityIndices += valueIdx
                    } else {
                        if (rawValueIdx in strings.indices) nonTargetStringIndices += rawValueIdx
                        if (valueType == TYPE_STRING && valueIdx in strings.indices) {
                            nonTargetStringIndices += valueIdx
                        }
                    }
                }
            }
            pos += chunkSize
        }

        require(manifestPackageIdx in strings.indices) {
            "Could not locate <manifest package=\"...\"> in AndroidManifest.xml"
        }
        require(manifestPackageIdx !in nonTargetStringIndices) {
            "StringPool index $manifestPackageIdx for <manifest package> is shared with another attribute"
        }
        require(manifestPackageIdx !in providerAuthorityIndices) {
            "StringPool index $manifestPackageIdx is shared between <manifest package> and <provider android:authorities>"
        }
        for (idx in providerAuthorityIndices) {
            require(idx !in nonTargetStringIndices) {
                "StringPool index $idx for <provider android:authorities> is shared with another attribute"
            }
        }

        val oldPackage = strings[manifestPackageIdx]
        if (oldPackage == newPackage) {
            return oldPackage to manifestBytes
        }

        strings[manifestPackageIdx] = newPackage
        for (idx in providerAuthorityIndices) {
            strings[idx] = rewriteAuthorities(strings[idx], oldPackage, newPackage)
        }

        val encodedStringsOut = ByteArrayOutputStream()
        val newOffsets = IntArray(stringCount)
        for (i in 0 until stringCount) {
            newOffsets[i] = encodedStringsOut.size()
            if (isUtf8) {
                encodeUtf8String(encodedStringsOut, strings[i])
            } else {
                encodeUtf16String(encodedStringsOut, strings[i])
            }
        }
        while (encodedStringsOut.size() % 4 != 0) {
            encodedStringsOut.write(0)
        }
        val newStringsBytes = encodedStringsOut.toByteArray()

        val stylesBytes = if (stylesStart != 0) {
            manifestBytes.copyOfRange(spOffset + stylesStart, spOffset + spChunkSize)
        } else {
            ByteArray(0)
        }
        val newStylesStart = if (stylesStart != 0) stringsStart + newStringsBytes.size else 0
        val newSpChunkSize = stringsStart + newStringsBytes.size + stylesBytes.size
        val newFileSize = xmlFileSize - spChunkSize + newSpChunkSize

        val out = ByteArray(manifestBytes.size - spChunkSize + newSpChunkSize)
        System.arraycopy(manifestBytes, 0, out, 0, spOffset)
        System.arraycopy(manifestBytes, spOffset, out, spOffset, stringsStart)
        writeU32LE(out, spOffset + 4, newSpChunkSize)
        writeU32LE(out, spOffset + 16, flags and SORTED_FLAG.inv())
        writeU32LE(out, spOffset + 24, newStylesStart)
        for (i in 0 until stringCount) {
            writeU32LE(out, spOffset + spHeaderSize + i * 4, newOffsets[i])
        }
        System.arraycopy(newStringsBytes, 0, out, spOffset + stringsStart, newStringsBytes.size)
        if (stylesBytes.isNotEmpty()) {
            System.arraycopy(stylesBytes, 0, out, spOffset + newStylesStart, stylesBytes.size)
        }
        val tailOffset = spOffset + spChunkSize
        System.arraycopy(
            manifestBytes,
            tailOffset,
            out,
            spOffset + newSpChunkSize,
            manifestBytes.size - tailOffset,
        )
        writeU32LE(out, 4, newFileSize)

        return oldPackage to out
    }

    fun renameResourcesArsc(arscBytes: ByteArray, oldPackage: String, newPackage: String): ByteArray {
        validatePackageName(newPackage)
        if (oldPackage == newPackage) return arscBytes
        require(arscBytes.size >= 12) { "Truncated resources.arsc" }
        require(readU16LE(arscBytes, 0) == RES_TABLE_TYPE) { "Invalid resources.arsc header type" }

        val out = arscBytes.copyOf()
        val headerSize = readU16LE(out, 2)
        val tableSize = readU32LE(out, 4)
        require(headerSize >= 12 && tableSize in headerSize..out.size) {
            "Invalid resources.arsc header bounds"
        }

        var offset = headerSize
        var matched = 0

        while (offset + 8 <= tableSize) {
            val chunkType = readU16LE(out, offset)
            val chunkSize = readU32LE(out, offset + 4)
            require(chunkSize >= 8 && offset + chunkSize <= tableSize) {
                "Invalid resources.arsc chunk at offset $offset"
            }
            if (chunkType == RES_TABLE_PACKAGE_TYPE) {
                require(chunkSize >= 12 + ARSC_PACKAGE_NAME_SLOT_BYTES) {
                    "Truncated RES_TABLE_PACKAGE chunk at offset $offset"
                }
                val packageId = readU32LE(out, offset + 8)
                if (packageId == 0x7f) {
                    val slotOffset = offset + 12
                    val existingPackage = decodeFixedUtf16Slot(out, slotOffset)
                    require(existingPackage == oldPackage) {
                        "Expected resources.arsc package '$oldPackage', found '$existingPackage'"
                    }
                    out.fill(0, slotOffset, slotOffset + ARSC_PACKAGE_NAME_SLOT_BYTES)
                    for (i in newPackage.indices) {
                        val ch = newPackage[i].code
                        out[slotOffset + i * 2] = (ch and 0xFF).toByte()
                        out[slotOffset + i * 2 + 1] = ((ch ushr 8) and 0xFF).toByte()
                    }
                    matched++
                }
            }
            offset += chunkSize
        }

        require(matched > 0) { "No package chunk with id 0x7f found in resources.arsc" }
        return out
    }

    private fun rewriteAuthorities(authorities: String, oldPackage: String, newPackage: String): String =
        authorities.split(';').joinToString(";") { segment ->
            when {
                segment == oldPackage -> newPackage
                segment.startsWith("$oldPackage.") -> newPackage + segment.substring(oldPackage.length)
                else -> segment
            }
        }

    private fun decodeFixedUtf16Slot(bytes: ByteArray, slotOffset: Int): String {
        val sb = StringBuilder()
        for (i in 0 until ARSC_PACKAGE_NAME_SLOT_BYTES / 2) {
            val ch = readU16LE(bytes, slotOffset + i * 2)
            if (ch == 0) break
            sb.append(ch.toChar())
        }
        return sb.toString()
    }

    private fun decodeUtf8String(bytes: ByteArray, offset: Int, endLimit: Int): String {
        var pos = offset
        require(pos < endLimit) { "Truncated UTF-8 string length at $offset" }
        val u16First = bytes[pos++].toInt() and 0xFF
        if ((u16First and 0x80) != 0) {
            require(pos < endLimit) { "Truncated UTF-8 string length at $offset" }
            pos++
        }
        require(pos < endLimit) { "Truncated UTF-8 byte length at $offset" }
        val u8First = bytes[pos++].toInt() and 0xFF
        val u8Len = if ((u8First and 0x80) != 0) {
            require(pos < endLimit) { "Truncated UTF-8 byte length at $offset" }
            ((u8First and 0x7F) shl 8) or (bytes[pos++].toInt() and 0xFF)
        } else {
            u8First
        }
        require(pos + u8Len < endLimit) { "Truncated UTF-8 string payload at $offset" }
        return String(bytes, pos, u8Len, Charsets.UTF_8)
    }

    private fun encodeUtf8String(out: ByteArrayOutputStream, value: String) {
        val u16Len = value.length
        val utf8 = value.toByteArray(Charsets.UTF_8)
        val u8Len = utf8.size
        require(u16Len <= 0x7FFF && u8Len <= 0x7FFF) {
            "String too long for AXML StringPool: u16=$u16Len, u8=$u8Len"
        }
        if (u16Len >= 0x80) {
            out.write(0x80 or (u16Len ushr 8))
            out.write(u16Len and 0xFF)
        } else {
            out.write(u16Len)
        }
        if (u8Len >= 0x80) {
            out.write(0x80 or (u8Len ushr 8))
            out.write(u8Len and 0xFF)
        } else {
            out.write(u8Len)
        }
        out.write(utf8)
        out.write(0)
    }

    private fun decodeUtf16String(bytes: ByteArray, offset: Int, endLimit: Int): String {
        var pos = offset
        require(pos + 2 <= endLimit) { "Truncated UTF-16 string length at $offset" }
        val first = readU16LE(bytes, pos)
        pos += 2
        val len = if ((first and 0x8000) != 0) {
            require(pos + 2 <= endLimit) { "Truncated UTF-16 string length at $offset" }
            val second = readU16LE(bytes, pos)
            pos += 2
            ((first and 0x7FFF) shl 16) or second
        } else {
            first
        }
        require(pos + (len.toLong() + 1) * 2 <= endLimit) { "Truncated UTF-16 string payload at $offset" }
        val chars = CharArray(len)
        for (i in 0 until len) {
            chars[i] = readU16LE(bytes, pos + i * 2).toChar()
        }
        return String(chars)
    }

    private fun encodeUtf16String(out: ByteArrayOutputStream, value: String) {
        val len = value.length
        if (len >= 0x8000) {
            writeU16LE(out, 0x8000 or ((len ushr 16) and 0x7FFF))
            writeU16LE(out, len and 0xFFFF)
        } else {
            writeU16LE(out, len)
        }
        for (ch in value) {
            writeU16LE(out, ch.code)
        }
        writeU16LE(out, 0)
    }

    private fun readU16LE(bytes: ByteArray, offset: Int): Int =
        (bytes[offset].toInt() and 0xFF) or
            ((bytes[offset + 1].toInt() and 0xFF) shl 8)

    private fun readI32LE(bytes: ByteArray, offset: Int): Int =
        (bytes[offset].toInt() and 0xFF) or
            ((bytes[offset + 1].toInt() and 0xFF) shl 8) or
            ((bytes[offset + 2].toInt() and 0xFF) shl 16) or
            ((bytes[offset + 3].toInt() and 0xFF) shl 24)

    private fun readU32LE(bytes: ByteArray, offset: Int): Int {
        val value = readI32LE(bytes, offset)
        require(value >= 0) { "Unsigned 32-bit value exceeds Int.MAX_VALUE at offset $offset" }
        return value
    }

    private fun writeU16LE(out: ByteArrayOutputStream, value: Int) {
        out.write(value and 0xFF)
        out.write((value ushr 8) and 0xFF)
    }

    private fun writeU32LE(bytes: ByteArray, offset: Int, value: Int) {
        bytes[offset] = (value and 0xFF).toByte()
        bytes[offset + 1] = ((value ushr 8) and 0xFF).toByte()
        bytes[offset + 2] = ((value ushr 16) and 0xFF).toByte()
        bytes[offset + 3] = ((value ushr 24) and 0xFF).toByte()
    }
}
