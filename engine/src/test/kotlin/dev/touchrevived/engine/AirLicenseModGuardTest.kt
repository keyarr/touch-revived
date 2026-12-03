package dev.touchrevived.engine

import kotlin.test.Test
import kotlin.test.assertFailsWith
import kotlin.test.assertTrue

class AirLicenseModGuardTest {
    private fun manifest(
        resultSha256: String,
        withLicense: Boolean = true,
        airLicenses: Map<String, AirLicense> = emptyMap(),
    ) = BundleManifest(
        formatVersion = 2,
        name = "guard-test",
        version = "1",
        source = SourceSpec(emptyList(), emptyList(), "assets/TTPixel.swf"),
        swf = SwfPatch(sourceSha256 = "original", resultSha256 = resultSha256),
        airLicense = if (withLicense) AirLicense("license", "license/license.txt", "license-sha") else null,
        airLicenses = airLicenses,
    )

    @Test
    fun rejectsModifiedSwfWhenLicenseIsPinned() {
        val error = assertFailsWith<ModsWithoutLicenseException> {
            validateAirLicenseForSwf("modified", manifest("original"))
        }
        assertTrue(error.message.orEmpty().contains("licença AIR"))
    }

    @Test
    fun acceptsUnmodifiedSwfWhenLicenseIsPinned() {
        validateAirLicenseForSwf("original", manifest("original"))
    }

    @Test
    fun acceptsModifiedSwfWhenNoLicenseIsPinned() {
        validateAirLicenseForSwf("modified", manifest("original", withLicense = false))
    }

    @Test
    fun acceptsModifiedSwfWhenMappedInAirLicenses() {
        val mapped = manifest(
            "original",
            withLicense = false,
            airLicenses = mapOf("modified-mapped" to AirLicense("license", "license/mod.txt", "mod-sha")),
        )
        validateAirLicenseForSwf("modified-mapped", mapped)
    }

    @Test
    fun rejectsUnmappedModifiedSwfWhenAirLicensesIsNonEmpty() {
        val mapped = manifest(
            "original",
            withLicense = false,
            airLicenses = mapOf("modified-mapped" to AirLicense("license", "license/mod.txt", "mod-sha")),
        )
        val error = assertFailsWith<ModsWithoutLicenseException> {
            validateAirLicenseForSwf("modified-unmapped", mapped)
        }
        assertTrue(error.message.orEmpty().contains("licença AIR"))
    }
}
