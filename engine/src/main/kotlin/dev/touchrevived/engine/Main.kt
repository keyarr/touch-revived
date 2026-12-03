package dev.touchrevived.engine

import java.io.File

/**
 * Host runner used to validate the bundle and the engine without a device:
 *   ./gradlew :engine:run --args="[--package-name <pkg>] source.apk bundle.at64 out.apk keys"
 */
fun main(args: Array<String>) {
    var packageNameOverride: String? = null
    val positional = mutableListOf<String>()
    var i = 0
    while (i < args.size) {
        val arg = args[i]
        when {
            arg == "--package-name" -> {
                if (i + 1 >= args.size) error("--package-name requires a value")
                val value = args[i + 1]
                if (value.startsWith("-")) error("invalid --package-name value: $value")
                packageNameOverride = value
                i += 2
            }
            arg.startsWith("--package-name=") -> {
                val value = arg.substringAfter('=')
                if (value.isEmpty() || value.startsWith("-")) error("invalid --package-name value: $value")
                packageNameOverride = value
                i++
            }
            arg.startsWith("--") -> error("unknown option: $arg")
            else -> {
                positional += arg
                i++
            }
        }
    }
    if (positional.size !in 3..4) {
        error("usage: main [--package-name <pkg>] <source.apk> <bundle.at64> <output.apk> [key-directory]")
    }
    packageNameOverride?.let(ApkPackageRenamer::validatePackageName)
    val source = File(positional[0])
    val bundle = File(positional[1])
    val output = File(positional[2])
    val keyDir = File(positional.getOrElse(3) { "build/test-keys" })

    val engine = PatchEngine(File(System.getProperty("java.io.tmpdir"), "touchrevived-engine"))
    val header = engine.readHeader(bundle)
    println("bundle: ${header.name} ${header.version}")

    val inspection = engine.inspect(source, header)
    println("source: ${inspection.sha256} supported=${inspection.supported}")
    check(inspection.supported) { "source not supported" }

    val identity = SigningStore.loadOrCreate(keyDir)
    val result = engine.patch(source, bundle, output, identity, packageNameOverride) { event ->
        when (event) {
            is PatchEvent.Step -> println("step ${event.id}: ${event.state}")
            is PatchEvent.Message -> println("  ${event.code.renderEnglish(event.args)}")
            is PatchEvent.Progress -> Unit
        }
    }
    println("output: ${result.output}")
    println("sha256: ${result.sha256}")
    println("size: ${result.size}")
    println("entries: ${result.entries}")
    println("signer: ${result.signerFingerprint}")
}
