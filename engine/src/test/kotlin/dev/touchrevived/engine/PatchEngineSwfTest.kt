package dev.touchrevived.engine

import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import org.junit.jupiter.api.Assumptions.assumeTrue

class PatchEngineSwfTest {
    @Test
    fun rejectsWrongSwfInputHash() {
        val source = byteArrayOf(1, 2, 3)
        assertFailsWith<IllegalStateException> {
            applySwfOperation(source, 3, SwfPatch(
                sourceSha256 = "wrong",
                resultSha256 = "unused",
                operation = "local-transform-v1",
            ), emptyMap())
        }
    }

    @Test
    fun rejectsUnknownSwfOperation() {
        val source = byteArrayOf(1, 2, 3)
        assertFailsWith<IllegalArgumentException> {
            applySwfOperation(source, 3, SwfPatch(
                sourceSha256 = PatchEngine.sha256(source),
                resultSha256 = "unused",
                operation = "local-transform-v99",
            ), emptyMap())
        }
    }

    @Test
    fun rejectsWrongTransformedSwfHashWhenFixtureIsProvided() {
        val path = System.getenv("AT64_SOURCE_SWF")
        assumeTrue(!path.isNullOrBlank())
        val source = File(path!!).readBytes()
        assertFailsWith<IllegalStateException> {
            applySwfOperation(source, 3, SwfPatch(
                sourceSha256 = PatchEngine.sha256(source),
                resultSha256 = "wrong",
                operation = "local-transform-v1",
            ), emptyMap())
        }
    }

    @Test
    fun appliesAuditedLocalTransformV1WhenFixtureIsProvided() {
        val path = System.getenv("AT64_SOURCE_SWF")
        assumeTrue(!path.isNullOrBlank())
        val source = File(path!!).readBytes()
        val expectedOutputHash = "496c3e5009b94ebabecf57beb3f5a0dfade967b8ba6e626cadd2446d0bd538c5"
        val result = applySwfOperation(source, 3, SwfPatch(
            sourceSha256 = "d941eab1489b086fadeddfa921d0ffd031a69113b058e81482732c9641664f21",
            resultSha256 = expectedOutputHash,
            operation = "local-transform-v1",
        ), emptyMap())
        assertEquals(expectedOutputHash, PatchEngine.sha256(result))
    }

    @Test
    fun appliesAuditedLocalTransformV2WhenFixtureIsProvided() {
        val path = System.getenv("AT64_SOURCE_SWF")
        assumeTrue(!path.isNullOrBlank())
        val source = File(path!!).readBytes()
        val expectedOutputHash = "7af9b0b195c20c1aa3b9790f3d203dfa0af2fb39acc4164207ab8fb7af7ed830"
        val result = applySwfOperation(source, 3, SwfPatch(
            sourceSha256 = "d941eab1489b086fadeddfa921d0ffd031a69113b058e81482732c9641664f21",
            resultSha256 = expectedOutputHash,
            operation = "local-transform-v2",
        ), emptyMap())
        assertEquals(expectedOutputHash, PatchEngine.sha256(result))
    }
}
