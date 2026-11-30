# Optional mods

I added three optional switches for the 1.7.7 source. They reproduce a small set of constants from the coolapk mod APK into the SWF that the AT64 bundle already produces. I did not adopt the mod APK itself, its signing chain, its extra components, or its recompiled runtime.

The switches are off by default, appear only for the original 1.7.7 APK (SHA-256 `836e6b3ec0cf37392257eb8efcdb7cce7d521385c7d4f698302742d214bce20f`), and reset when the source changes. The engine refuses them for any other SWF and verifies the output hash of each of the eight combinations.

What changes:

`canvasImport` raises `DEFAULT_IMPORT_PIXEL_LIMIT` and `BIG_MODE_DIMENSION` from 2048 to 8192, `PIXEL_LIMIT_PER_AXIS` from 4096 to 8192, the last `cMegaPixelArray` entry from 4000 to 8190, and the stale `12 MP` label to `67 MP`. The mod left that label wrong; I corrected it.

`moreLayers4k` changes the three `getMaxPixelCount()` budget returns to 167772160. `maxLayers()` is untouched. The layer gain follows from the larger pixel budget and depends on the device's RAM tier, so the UI does not promise a fixed layer count.

`maxZoom` changes `TTEditorView.MAX_ZOOM` from 4 to 96. `MIN_ZOOM` is untouched. 1:1 (100%) was already reachable at the old ceiling; the switch raises the absolute ceiling.

All three are experimental and unvalidated on a device. The 8192 px limits carry a real stability and memory risk. The panel states this permanently.

The transforms locate constants by class, method, and multiname, not by byte offsets: the legacy bsdiff step reserializes the ABC. Output hashes for every combination are baked into `SwfTransformations` and checked at runtime. Unit tests verify them when `AT64_MOD_SWF` points at the audited 1.7.7 SWF (SHA-256 `fd852be255683529c076dfaa77c46d4fd090fef3777129bb792f7cc1b41d7664`).

The camera cutout option is separate from the SWF mods and applies to both 1.3.7 and 1.7.7. `shortEdges` is the default: the canvas draws under the cutout. I added that mode in d3f7812; it was never removed. The option switches the DEX getter to `never`, so Android keeps content clear of the cutout. That reduces the usable screen area, which is the tradeoff the user opts into explicitly.

Each bundle carries a second bsdiff delta against the same shell DEX for this option. The engine verifies the input, delta, and output hashes and never falls back to the default DEX on a mismatch. Regenerating the `never` deltas with `tools/patch_bundle_dex.py --cutout-mode never --emit-delta` does not yield byte-identical files: smali reassembly is nondeterministic across JVM runs, so two runs produce different bytes that still disassemble to the same smali. Semantic equivalence is what matters, verified by a smali diff. If the bundles change, both delta assets must be replaced and all three pinned hashes per variant (delta, input, output) in `PatchRepository` must be updated.
