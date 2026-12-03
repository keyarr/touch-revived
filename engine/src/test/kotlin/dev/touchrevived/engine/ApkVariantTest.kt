package dev.touchrevived.engine

import kotlin.test.Test
import kotlin.test.assertEquals

class ApkVariantTest {
    @Test
    fun detectsOriginal177() {
        assertEquals(
            ApkVariant.V177,
            ApkVariant.detectVariant("836e6b3ec0cf37392257eb8efcdb7cce7d521385c7d4f698302742d214bce20f"),
        )
    }

    @Test
    fun detectsOriginal137() {
        assertEquals(
            ApkVariant.V137,
            ApkVariant.detectVariant("c57e409493f46f4b9404678a777e23cee7fedcf921427435f4767efda5823a85"),
        )
    }

    @Test
    fun coolapkModIsUnknown() {
        assertEquals(
            ApkVariant.UNKNOWN,
            ApkVariant.detectVariant("e5b0d8b354bd5d1c2dea23f031bf58ab34f61b022e77de4326b6ae5b7822b2a3"),
        )
    }

    @Test
    fun randomHashIsUnknown() {
        assertEquals(ApkVariant.UNKNOWN, ApkVariant.detectVariant("0123456789abcdef"))
    }
}
