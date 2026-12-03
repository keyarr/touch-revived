package dev.touchrevived.engine

enum class ApkVariant {
    V137,
    V177,
    UNKNOWN,
    ;

    companion object {
        private const val V137_SHA256 = "c57e409493f46f4b9404678a777e23cee7fedcf921427435f4767efda5823a85"
        private const val V177_SHA256 = "836e6b3ec0cf37392257eb8efcdb7cce7d521385c7d4f698302742d214bce20f"

        fun detectVariant(sha256: String): ApkVariant = when (sha256.lowercase()) {
            V137_SHA256 -> V137
            V177_SHA256 -> V177
            else -> UNKNOWN
        }
    }
}
