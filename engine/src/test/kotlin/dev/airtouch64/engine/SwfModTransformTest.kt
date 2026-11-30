package dev.airtouch64.engine

import org.junit.jupiter.api.Assumptions.assumeTrue
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith

class SwfModTransformTest {
    private val expectedHashes = mapOf(
        ModSelection() to "fd852be255683529c076dfaa77c46d4fd090fef3777129bb792f7cc1b41d7664",
        ModSelection(maxZoom = true) to "9a884d0bb305e35644ffae6e134ecec753e6ea3044e37d0aa5c772eff196c89f",
        ModSelection(moreLayers4k = true) to "55b3d272de76bbf43ca027adf342ea0358129bb3f64e652a448c64ccedb37fc5",
        ModSelection(moreLayers4k = true, maxZoom = true) to "41b58d7c1a66ef0c25aadb85992009594815a5635798df1d166ef8eaef39eb86",
        ModSelection(canvasImport = true) to "d5a8f0ec6453bae122daad18f22c72b5547e82665052f6526ef2372e36d79c30",
        ModSelection(canvasImport = true, maxZoom = true) to "13733e516b65c0c5d590040c79df0a78fa49abcf99e98db7ad087485b96b6193",
        ModSelection(canvasImport = true, moreLayers4k = true) to "449d2bfa9794582e1389842af043ebb8802e959147bd715dd1aa056918d0641d",
        ModSelection(canvasImport = true, moreLayers4k = true, maxZoom = true) to "c9d444d3a07daa519c083df2d9d58546a6f069f0cdff28763a6f3bcc40ecb934",
    )

    private fun fixture(): ByteArray {
        val path = System.getenv("AT64_MOD_SWF")
        assumeTrue(!path.isNullOrBlank())
        return File(path!!).readBytes()
    }

    @Test
    fun noModsReturnTheSameBytes() {
        val raw = byteArrayOf(1, 2, 3, 4)
        assertEquals(PatchEngine.sha256(raw), PatchEngine.sha256(SwfTransformations.applyMods(raw, ModSelection.NONE)))
    }

    @Test
    fun modsRejectUnexpectedInputHash() {
        assertFailsWith<IllegalArgumentException> {
            SwfTransformations.applyMods(byteArrayOf(1, 2, 3), ModSelection(canvasImport = true))
        }
    }

    @Test
    fun enabledLabelsDescribeOnlySelectedMods() {
        assertEquals(emptyList<String>(), ModSelection.NONE.enabledLabels())
        assertEquals(
            listOf("canvas import", "max zoom"),
            ModSelection(canvasImport = true, maxZoom = true).enabledLabels(),
        )
    }

    @Test
    fun eachCombinationMatchesItsBakedHash() {
        val raw = fixture()
        for ((mods, hash) in expectedHashes) {
            assertEquals(hash, PatchEngine.sha256(SwfTransformations.applyMods(raw, mods)), "mods=$mods")
        }
    }

    @Test
    fun applyingTheSameModsTwiceIsIdempotent() {
        val raw = fixture()
        val mods = ModSelection(canvasImport = true, moreLayers4k = true, maxZoom = true)
        val once = SwfTransformations.applyMods(raw, mods)
        val twice = SwfTransformations.applyMods(once, mods)
        assertEquals(PatchEngine.sha256(once), PatchEngine.sha256(twice))
    }

    @Test
    fun modOrderDoesNotAffectTheResult() {
        val raw = fixture()
        val canvas = ModSelection(canvasImport = true)
        val zoom = ModSelection(maxZoom = true)
        val layers = ModSelection(moreLayers4k = true)
        val first = SwfTransformations.applyMods(SwfTransformations.applyMods(SwfTransformations.applyMods(raw, canvas), zoom), layers)
        val second = SwfTransformations.applyMods(SwfTransformations.applyMods(SwfTransformations.applyMods(raw, layers), canvas), zoom)
        assertEquals(PatchEngine.sha256(first), PatchEngine.sha256(second))
        assertEquals(
            requireNotNull(expectedHashes[ModSelection(canvasImport = true, moreLayers4k = true, maxZoom = true)]),
            PatchEngine.sha256(first),
        )
    }
}
