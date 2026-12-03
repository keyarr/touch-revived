# Project status

## Product

Air Touch 64 is an Android patcher for Photoshop Touch. It embeds `app/src/main/assets/bundle.at64`, selects the original APK, and produces the PS Touch Revived ARM64 APK. The original Adobe APK is not stored in this repository.

The app supports Android 8.0 (API 26) and newer, and has Portuguese and English strings. It accepts only the source APK whose SHA-256 is listed in the bundle manifest:

```text
c57e409493f46f4b9404678a777e23cee7fedcf921427435f4767efda5823a85
```

This is the Photoshop Touch 1.3.7 variant used to create the current bundle. Other repackaged or region-specific APKs are rejected even if they report the same version. The app links to APKMirror and APKPure for the source APK but does not host or verify those downloads.

## App flow

1. The app loads the embedded `.at64` bundle into `filesDir/bundle/bundle.at64` and validates its AT64 header.
2. The user picks the source APK. The app copies it to cache and checks its SHA-256 and required entries against the bundle header.
3. The engine decrypts the bundle using key material derived from the source APK, applies the local SWF transformation, DEX and resource patches, then assembles the AIR ARM64 shell and native libraries.
4. The APK is aligned, signed with a persistent per-install key, and verified on device.
5. The user opens the Android package installer or saves the APK through the system document picker.

Patching runs in the ViewModel, not a foreground service; keep Air Touch 64 open while patching.

The signing key is stored in the app's private files and is removed when the app is uninstalled. APKs produced by different installations have different signing certificates and cannot update one another in place. The generated APK uses a different key from Adobe's original APK, so it installs as a separate app. The source Android package installer may require the user to allow installs from Air Touch 64.

## Project pieces

- `app/`: Compose UI, bundle and APK import, install handoff and on-device orchestration.
- `engine/`: Kotlin patch engine shared by Android and the host runner. It reads and decrypts `.at64` bundles, validates inputs and patch outputs, writes aligned ZIP entries, signs and verifies the output.
- `engine/src/main/kotlin/dev/airtouch64/engine/BundleCrypto.kt`: reads AT64 formats 2 through 4. `bundle.at64` (1.3.7) uses outer format 4 and inner manifest version 3, while `bundle-1.7.7.at64` (1.7.7) uses outer format 3 and inner manifest version 2. The authenticated JSON header accompanies a ZIP payload encrypted with AES-GCM.
- `tools/make_bundle.py`: host-side generator. Release runs require `--require-local-swf`; SWF deltas need `--allow-swf-delta`. It supports `resource-v1` (with `resource-v2` fallback for shader `<filter>` header normalization) and `--copy-launcher-icons` (validates PNG signature and IHDR dimensions against `--final`, sourcing the 7 launcher icon PNGs from `--source` instead of bundling AAPT2-crunched shell icons; without the flag, `sourceCopies` stays at 10). Generation verifies transform hashes and checks the reconstructed APK entry by entry before writing, expecting those 7 icon entries from `--source` instead of `--final` when `--copy-launcher-icons` is passed. `.at64` output is encrypted.
- `tools/resource_transforms.py` and `engine/src/main/kotlin/dev/airtouch64/engine/ResourceTransformations.kt`: shared deterministic resource transforms accepting `resource-v1` and `resource-v2`, 11 locales (including `ko`, `zh-CN`, and `zh-TW`), and both `ttgallerysettingsdetailpanelmodule.cabmod` and `ttgallerysettingspanelmodule.cabmod`. `resource-v1` is byte-for-byte unchanged so the 1.3.7 bundle stays unaffected.
- `app/src/main/assets/bundle.at64` and `app/src/main/assets/bundle-1.7.7.at64`: embedded app bundles for 1.3.7 and 1.7.7. Root `bundle.at64` is an ignored generated distribution copy.

## Build and run

The Gradle wrapper uses Gradle 8.13. The project targets Java 17 bytecode; Java 21 is required as the Gradle runtime (Java 25 breaks Gradle 8.13, and `/usr/lib/jvm/java-21-openjdk` may be empty on some hosts—use a JDK 21 installation such as `$HOME/.sdkman/candidates/java/<jdk-21>`).

Build the debug app:

```sh
JAVA_HOME=<path-to-jdk-21> ./gradlew :app:assembleDebug
```

Run the host patcher with a supported source APK and an `.at64` bundle:

```sh
JAVA_HOME=<path-to-jdk-21> ./gradlew :engine:run --args="SOURCE.apk BUNDLE.at64 build/out.apk build/test-keys"
```

Pass `--package-name <pkg>` (or `--package-name=<pkg>`) in `--args` to override the output APK package name; the positional `<source.apk> <bundle.at64> <output.apk> [key-directory]` form stays unchanged.

Run the Android instrumentation test. It uses the embedded bundle and expects the supported source APK at `/data/local/tmp/pstouch-source.apk`:

```sh
adb push SOURCE.apk /data/local/tmp/pstouch-source.apk
JAVA_HOME=<path-to-jdk-21> ./gradlew :app:connectedDebugAndroidTest
```

The release build reads signing values from an untracked `keystore.properties` file or the `AIRTOUCH_RELEASE_*` environment variables. See `keystore.properties.example`. Without release signing configured, the release APK is unsigned.

To regenerate the 1.3.7 bundle, build the AIR shell and final APK on a host with AIR SDK, FFDec, NDK and `bsdiff4` available, then run:

```sh
python3 tools/make_bundle.py --base BASE.apk --final FINAL.apk --source SOURCE.apk --output BUNDLE.at64 --require-local-swf --copy-launcher-icons
```

For the 1.7.7 bundle, which uses an SWF delta and copies launcher icons from `--source`:

```sh
python3 tools/make_bundle.py --base BASE.apk --final FINAL.apk --source SOURCE.apk --output app/src/main/assets/bundle-1.7.7.at64 --allow-swf-delta --copy-launcher-icons --name "Ps Touch 1.7.7 Landscape ARM64" --version 1.0.0 --package-name air.org.psccrevived.pstouch177
```

Pass `--package-name <pkg>` to embed an optional `packageName` field in the bundle header and manifest, and `--copy-launcher-icons` to source the 7 launcher icon PNGs from `--source` instead of `--final` (without it, `sourceCopies` stays at 10). The `--base`, `--final` and `--source` APKs are host build inputs and are not stored in this repository.

## Verified behavior

Recorded from the latest validation runs:

1.3.7 (`app/src/main/assets/bundle.at64`; `resource-v1` unchanged):

- Current size: 9,691,847 bytes (upgraded from `local-transform-v1` to `local-transform-v2` with the initial `Event.RESIZE` dispatch; previously 9,690,588 bytes after migrating the 7 launcher icons (`res/{cH,7j,_J,mS,ly,hW,Ba}.png`) from `shell/res/` to `sourceCopies` with `--copy-launcher-icons`, keeping `resource-v1` byte-for-byte unchanged and preserving all 5 `resourceOverrides` and 13 `resourceTransforms`).
- `sourceCopies` increased from 10 to 17; the inner ZIP dropped from 82 to 75 entries (none of the 7 launcher PNGs remain in `shell/res/`).
- The audited SWF changes are `TTApplication.applicationWillRun` startup handling, `TTSyncEngine.initialize` local sync selection, and brush color/opacity handling in `TTBrushTool` and `TTPaintTool`. The reference comparison found no camera or splash changes for this supported source. ABC serialization differences do not imply a behavior difference; the transform is gated by its complete output hash and the method-level selectors.
- Startup keeps the Stage reference on the expected namespace and replaces the startup expression in place. Sync forces `TTExtensionWrapper.instance.isAvailable()` false so SyncFile stays local. Painting accumulates opaque white coverage, then applies the brush color and opacity when finalizing; eraser and pen-eraser branches remain intact. Camera permission and app-splash edits belong to other source variants, and the Android insets fix is a DEX change.

- `--require-local-swf --copy-launcher-icons` regenerated the bundle from the supported source APK, approved ARM64 base and final APK. End-to-end patching produces a valid signed APK with 353 non-signature entries: 346 entries are byte-for-byte identical to the previous build, and the 7 launcher icons match the source APK and are written with `STORE` and 4-byte alignment.
- The embedded 1.3.7 bundle uses manifest version 3 (`local-transform-v2`) and outer AT64 version 4. Its 75-entry payload has no `patches/swf.bdf` or main `assets/TTPixel.swf`; shell and extension SWFs remain.
- Current `local-transform-v2` output SWF SHA-256 is `7af9b0b195c20c1aa3b9790f3d203dfa0af2fb39acc4164207ab8fb7af7ed830`. A previous `local-transform-v1` run (`496c3e5009b94ebabecf57beb3f5a0dfade967b8ba6e626cadd2446d0bd538c5`) passed host patching, the API 35 device test signature verification, and the 353-entry check.
- All eight EGL shader rendering tests passed using shaders reconstructed from the source APK.
- All four transformed shaders compiled and drew through GLES 2 on the API 35 emulator using the generated APK. Comic, Posterize Color and Threshold also previewed on a transparent canvas in the app; Replace Color is categorized as `generic` and is not exposed in the filter menu.
- The patched APK launched on the API 35 emulator. The About screen showed the expected project text in English, Portuguese and Japanese, including the project-source and third-party notice labels.
- `python3 -m unittest discover -s tools`, `:engine:test` and `:app:assembleDebug` passed.
- A previous build's full patch pipeline, signing and verification passed on a Galaxy S24 Ultra running Android 16; that device check predates the resource transformation bundle.

1.7.7 (`app/src/main/assets/bundle-1.7.7.at64`):

- Current size: 14,278,474 bytes (DEX-only rotation fix in `tools/patch_bundle_dex.py`, requesting `SCREEN_ORIENTATION_SENSOR_LANDSCAPE` from both the PS Touch ANE bridge and AIR's `OrientationManager`; the AIR descriptor is untouched so the license still matches, and the previous 14,273,459 bytes were the SWF resize-dispatch update).
- Uses outer AT64 `formatVersion = 3` and inner `manifest.json` `formatVersion = 2`, with `name = "Ps Touch 1.7.7 Landscape ARM64"`, `packageName = "air.org.psccrevived.pstouch177"`, and `version = "1.0.0"`.
- `resourceOverrides` dropped from 17 to 1 (only `assets/resource/application/about.txt`).
- `resourceTransforms` increased from 0 to 16: 12 entries using `resource-v1` (11 `application.zstrings` across locales including `ko`, `zh-CN`, and `zh-TW`, plus `gallery/ttgallerysettingspanelmodule.cabmod`) and 4 `.fs` shaders using `resource-v2` (`comic.fs`, `posterize.fs`, `replacecolor.fs`, `threshold.fs`).
- `sourceCopies` increased from 10 to 17, adding the 7 launcher icons from the 1.7.7 source APK (`res/drawable-ldpi|mdpi|hdpi|xhdpi|xxhdpi|xxxhdpi/icon.png` and `res/drawable-xhdpi/ouya_icon.png` mapped to `res/{cH,7j,_J,mS,ly,hW,Ba}.png`). None of those 7 PNGs remain in `shell/`, and the original PNGs are written to the final APK with `STORE` and 4-byte alignment.
- `dexPatches` (1, now including the sensor-landscape orientation fix; patched DEX `39b28b2e5a872e2b286fba3534a34c3d40b8ac9a440d48cc444b42c9bc0cf2f9`, delta 102,765 bytes), `swf` (delta), and `nativeLibs` (1).
- End-to-end patching of 1.7.7 produces a valid signed APK with 443 non-signature entries; all 16 transformed resources match the previous overrides byte-for-byte, and all 7 launcher icons match the source APK.

The current embedded bundles are `app/src/main/assets/bundle.at64` (1.3.7) and `app/src/main/assets/bundle-1.7.7.at64` (1.7.7).

## Canvas touch offset with system navigation

AIR's `AIRWindowSurfaceView.surfaceChanged()` treats every same-orientation height shrink as a soft keyboard resize. It queues `nativePerformWindowPanning(delta)`, sets `mSurfaceChangedForSoftKeyboard` and returns before updating `mHt` or sending the `ON_SIZE_CHANGED` event. When the navigation bar appears, the surface shrinks by the bar height, so the Stage keeps the taller size while the surface is shorter and drawing ends up offset from the touch point. Hiding the navigation bar made the offset disappear because the false keyboard branch never ran.

The bundle's `classes.dex` patch applies eight AIR Android fixes (`tools/patch_bundle_dex.py`):

1. `AIRWindowSurfaceView.surfaceChanged()`: gates the soft-keyboard panning branch on `WindowInsets.getInsets(WindowInsets.Type.ime()).bottom` (API 30+) and only takes the keyboard panning path when an IME is actually visible. Otherwise it falls through to the normal resize path, which updates `mHt`, dispatches the size-changed event and resets `mSkipHeightFromTop`. Below API 30 and when insets are unavailable, the previous behavior is kept.
2. `AndroidActivityWrapper$4.onApplyWindowInsets()`: drops the `WindowInsets.Type.navigationBars()` inset and `Math.max(ime, navBar)` computation, keeping only `WindowInsets.Type.ime()` and gating `PanEventData` / `Entrypoints.registerPanningCallback` behind `if-lez` on `ime.bottom` so navigation bar insets alone do not trigger window panning.
3. `AIRWindowSurfaceView$4.run()`: removes the manufacturer/status-bar guard so `window.setFlags(0x400, 0x400)` (`FLAG_FULLSCREEN`) runs unconditionally on all devices, including Realme/ColorOS builds.
4. `AIRRuntimeCheck.displayCutoutMode()`: returns `"shortEdges"` unconditionally.
5. `AndroidActivityWrapper.onAttachedToWindow()`: inside the `SDK_INT > 28 && window != null && displayCutoutMode() != null` branch (coupled to `patch_cutout_mode_smali()`), after setting cutout attributes, applies `FLAG_FULLSCREEN` (`0x400`) and on API 30+ calls `setDecorFitsSystemWindows(false)` plus `WindowInsetsController.setSystemBarsBehavior(BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE)` and `hide(statusBars() | navigationBars())`.
6. `AIRWindowSurfaceView.HideSystemUI()`: on API 30+, uses `WindowInsetsController` (`setSystemBarsBehavior(2)` + `hide(statusBars() | navigationBars())`) before falling back to the legacy `setSystemUiVisibility(0x1707)` path below API 30.
7. `AIRWindowSurfaceView.clearFullScreen()`: replaced with an immediate `return-void` no-op (reversible workaround; both embedded apps declare `<fullScreen>true</fullScreen>`) so `AIRWindowSurfaceView$5.run()` cannot strip `FLAG_FULLSCREEN` or reset system UI visibility.
8. `com.adobe.ttpixel.extension.utils.FnSetRequestedOrientation.call()` and `OrientationManager.setRequestedOrientationByReflection()`: request `SCREEN_ORIENTATION_SENSOR_LANDSCAPE` so the 1.7.7 canvas follows device rotation between the two landscape directions. See "Device rotation (1.7.7)".

The canonical `surfaceChanged` patch lives in the PS Touch Revived `experiments/ttpixel-arm64-test/patch-android-insets.py`.

Note on v0.1.4: the original v0.1.4 release APK (`8e30ae03065b03f9c2738901ba1c36151efcc341f21608130b88b728aa506a07`) shipped a dirty `SwfTransformations` build and must be replaced by v0.1.5 (`versionCode = 6`, `versionName = "0.1.5"`).

Status: `surfaceChanged()` is confirmed on a Galaxy A54 (`SM-A546E`), Android 15, 1080x2340, 421 dpi override, three-button navigation. A cold launch with the navigation bar visible keeps the `Ps Touch` top bar and newly drawn strokes land under the finger. Before the fix, the brush landed about 122 px above the touch point and the toolbar was hidden; leaving the app and returning from recents repaired it, consistent with the new surface taking the normal resize path.

Untested: the `onApplyWindowInsets` IME-only panning gate, `AIRWindowSurfaceView$4` fullscreen fix, `AIRRuntimeCheck.displayCutoutMode` `"shortEdges"` fix on a physical Realme device, and the edge-to-edge / `HideSystemUI` / `clearFullScreen` fullscreen fixes. The Galaxy S24 Ultra (`SM-S928B`) was validated by the user on Android 16 with ~2x UI and no `invalid license` warning; the Galaxy A54 (`SM-A546E`) case above is confirmed for three-button navigation. Gesture navigation, landscape at runtime and the IME/keyboard path remain pending.

## Initial UI scaling (1x vs 2x)

Both 1.3.7 and 1.7.7 share a startup bug in `TTApplication.setupUIScaling(stage)`: it only registers an `Event.RESIZE` listener whose closure computes `zoomFactor` from the stage size (`min(stageW, stageH) / 480`, typically 2) without computing it initially. Stabilizing the window early via the DEX fullscreen patches removed the accidental system-bar resize after `CABFramework` init, leaving `zoomFactor` at `1` and the UI minuscule.

`SwfTransformations.patchInitialResizeDispatch` (invoked by `local-transform-v2` for 1.3.7 and `tools/patch_bundle_swf.py` for 1.7.7) injects `stage.dispatchEvent(new Event(Event.RESIZE))` at the end of `TTPixel::iinit` right after `CABDriverAIR.start(...)` and before `returnvoid` (outside the existing `try/catch` block, reusing existing constant-pool multinames).

Verified:

- Static: `./gradlew :engine:test` passes with 59 tests, 0 failures and 14 pre-existing skips; `python3 -m unittest discover -s tools` passes with 45 tests and 5 skips. JDK 21 is required as the Gradle runtime on this host (Java 25 breaks the Kotlin compiler). The transform is idempotent on both bundles; output hashes are `7af9b0b1...` (bundle.at64 v3), `fd852be2...` (1.7.7 delta) and `f3aab8c6...` (no-resize variant).
- Bytecode: the AVM2 disassembly shows the injected `getlocal` operands use indices from the multiname pool of the obfuscated SWF; sequence and stack are correct (`maxStack = 3`), inserted after `start(2)` and before `returnvoid`, with no semantic gap.
- Instrumentation on an x86 AVD: `adb shell am instrument -w -r -e class dev.airtouch64.app.DevicePatchTest dev.airtouch64.test/androidx.test.runner.AndroidJUnitRunner` passed (2 tests). The runner belongs to `applicationId` `dev.airtouch64`, not `dev.airtouch64.app`. `testFullPatchPipelineOnDevice` confirmed hash `7af9b0b1...` on the device; `test177BundleSelectionAndRotationOutput` passed with 443 entries and a landscape `aspectRatio` (the descriptor stays `landscape`/`autoOrients=false`; rotation is handled in the DEX). `patch_ms=9786`, `peak_pss_kb=223836`.
- Regression: a new unconditional test, `injectsResizeDispatchIntoMinimalSyntheticIinit` in `engine/src/test/kotlin/dev/airtouch64/engine/AbcFileTest.kt:434-563`, checks the injected byte sequence without fixtures or environment setup. The end-to-end `applySwfOperation` path for `local-transform-v2` with hash checking remains fixture-gated.

Verified on x86 (A/B): on the x86_64 API 35 AVD with NDK translation (`libndk_translation.so`), the host patch with the corrected license (`host-177.apk`) opened with a live PID and no `invalid license` or `Security warning` in logcat. Screenshots `/tmp/opencode/lic-resize-final.png` (UI ~2x: toolbar ~92 px, labels ~60 px) versus the control `/tmp/opencode/x86-noresize.png` (~1x: labels ~16 px) confirm the 2x scaling. This is NDK translation on x86, not an ARM64 device.

Verified on physical ARM64 hardware: the user installed `/tmp/opencode/lictest/host-177.apk` on a Galaxy S24 Ultra (`SM-S928B`, serial `RXCY904E9PM`, native `arm64-v8a`, Android 16 / API 36, no NDK translation) with `adb -s RXCY904E9PM install -r /tmp/opencode/lictest/host-177.apk` (Success; no prior PS Touch package was present, nothing was uninstalled), then launched it with `adb -s RXCY904E9PM shell monkey -p air.org.psccrevived.pstouch177 -c android.intent.category.LAUNCHER 1`. The APK uses package `air.org.psccrevived.pstouch177` (SHA `2a079421...`, SWF `fd852be2...`, license `aecc7b3a...`). The user confirmed "Resolveu": the UI renders at ~2x and no `invalid license` warning appears on the device. The host QEMU2 emulator (37.2.13, x86_64) still refuses the arm64 image with "Avd's CPU Architecture 'arm64' is not supported by the QEMU2 emulator on x86_64 host"; the x86 A/B above runs through NDK translation only.

Pending: gesture navigation, landscape at runtime and the IME/keyboard path were not explicitly tested by the user and remain pending.

## Device rotation (1.7.7)

PS Touch 1.7.7 is a landscape app: its manifest metadata sets `aspectRatio=landscape` and `autoOrients=false`, and the SWF locks Android to one fixed orientation at startup. Two paths do the locking:

1. `com.adobe.ttpixel.extension.utils.FnSetRequestedOrientation.call()` is the ANE bridge behind `TTNEUtils.requestedOrientation`. `TTOrientationLock.updateOrientationLock()` calls it with `Activity.setRequestedOrientation()` using the stage's current orientation.
2. `com.adobe.air.OrientationManager.setRequestedOrientationByReflection()` is AIR's own path, used when the extension is unavailable, which applies the descriptor's `landscape` aspect ratio.

Either path pins the activity to a single landscape position, so rotating the device does nothing.

`tools/patch_bundle_dex.py` rewrites both paths to request `SCREEN_ORIENTATION_SENSOR_LANDSCAPE` (6). This keeps the fixed landscape layout intact and lets Android rotate the canvas between landscape-left and landscape-right. Portrait is intentionally not enabled because the 1.7.7 UI is landscape-only.

Do not fix this in `assets/META-INF/AIR/application.xml`: changing `<autoOrients>` or `<aspectRatio>` invalidates the AIR license, and the runtime answers with `Security warning - invalid license` / `Your application package may have been modified` before exiting with SIG:9. Keeping the change in the DEX leaves the SWF (`fd852be2...`) and its license (`aecc7b3a...`) untouched, so no license regeneration is needed.

Verified on the x86_64 API 35 AVD (NDK translation), installing the output under package `com.adobe.pstouch` (see the descriptor-rename limitation below; the `air.org.psccrevived.pstouch177` package exits on this AVD with or without this change):

- `dumpsys activity activities` reports `requestedOrientation=SCREEN_ORIENTATION_SENSOR_LANDSCAPE`; the unpatched control reports `SCREEN_ORIENTATION_LANDSCAPE`.
- With `adb emu sensor set acceleration 9.81:0:0` the display is orientation 1 and with `-9.81:0:0` it flips to orientation 3, while the app stays alive. The unpatched control stays at orientation 1 for both inputs.
- Logcat had no `invalid license` or modified-package warning in the patched run.

A byte-level diff of the patched DEX against the previous build touches only `OrientationManager.smali` and `FnSetRequestedOrientation.smali`. Physical-phone confirmation of the rotation is still pending.

## Side-by-side package names

The 1.3.7 bundle (`app/src/main/assets/bundle.at64`) keeps `air.org.psccrevived.pstouch`, while the 1.7.7 bundle (`app/src/main/assets/bundle-1.7.7.at64`) sets `packageName` in its header/manifest to `air.org.psccrevived.pstouch177` so both patched APKs can be installed side by side. When `packageName` (or `--package-name`) is set, the engine rewrites `AndroidManifest.xml` (the package name and provider authorities) and `resources.arsc`.

Resolved: the AIR license is no longer a stale asset. `assets/META-INF/AIR/license.txt` binds the exact SWF bytes, so the old `invalid license` / SIG:9 failure came from an APK built with the patched SWF but still carrying the previous license. The descriptor package rename is a separate, still-unresolved limitation: the AIR `application.xml` descriptor keeps `org.psccrevived.pstouch`, so on device the HARMAN runtime may show a `showInvalidPackage` warning and `ResourceFileManager` may fail to resolve `<package>.R` and fall back to RGB565. That rename was not the cause of `invalid license`. See "AIR license injection" below for the fix and pinned artifacts.

## AIR license injection

Cause: `assets/META-INF/AIR/license.txt` binds the exact bytes of `assets/TTPixel.swf`. The bundle was updated with the patched SWF but the APK kept the old license, so the AIR runtime rejected it with `invalid license` and exited with SIG:9. Renaming the package was not the cause.

Fix: the manifest declares an `airLicense` entry for `assets/META-INF/AIR/license.txt` with `bundlePath` `license/license.txt`. `PatchEngine.kt:168-171` reads that entry from the bundle, validates its SHA-256 and injects it into the APK before signing. The license is generated per bundle and carried in the `.at64` artifact.

Pinned licenses (ADT is not byte-reproducible, so the licenses are pinned as artifacts by user decision):

- 1.7.7: `aecc7b3a09496a2c972b4a1bdaeff5e1315ab538bad17587a940e63fc817af7c` (validated on the S24 Ultra: install via `adb`, ~2x UI, no `invalid license` warning).
- 1.3.7: `a3a8cdf73bb5b8d816e4e7758d87888e14c41ce3900e92a2e8d490c5996ea0d9` (new; validated by hash, signature and instrumentation, but not launched on a device because of a package conflict with the installed upstream).

Bundles: `bundle.at64` = `b22c122e...` (1.3.7), `bundle-1.7.7.at64` = `d56c46bc...` (1.7.7). SWFs: `7af9b0b1...` (1.3.7), `fd852be2...` (1.7.7). Entry counts: 353 (1.3.7) and 443 (1.7.7).

Tests: `:engine:test` 59 tests (0 failures, 14 skips) and `python3 -m unittest discover -s tools` 45 tests (0 failures, 5 skips); `apksigner` v1+v2 verification passed on the host patches.

Instrumentation on x86: `adb shell am instrument -w -r -e class dev.airtouch64.app.DevicePatchTest dev.airtouch64.test/androidx.test.runner.AndroidJUnitRunner` passed (2 tests). New assertions check the injected license and the 353/443 entry counts. The 1.3.7 patched APK was not launched on a device because its package conflicts with the installed upstream; launching 1.3.7 is pending a separate device. The x86 A/B visual result is recorded in "Initial UI scaling (1x vs 2x)" above.

## Known limitations

- The AIR startup splash remains; removing it requires a commercial AIR SDK license.
- Camera Fill does not work and produces a white render.
- Directional Light does not work correctly.
- Watercolor produces odd results.
- Setting Comic or Posterizer to values near 1 can break the photo.
- Canvas touch with system navigation is confirmed only for the A54 cold-launch case; gesture navigation, landscape, the IME path, and validation of the new edge-to-edge / `HideSystemUI` / `clearFullScreen` fixes remain pending. The S24 Ultra was validated for ~2x UI and absence of `invalid license`; the A54 for the cold-launch touch case.
- 1.7.7 rotation follows the device between the two landscape directions (`SCREEN_ORIENTATION_SENSOR_LANDSCAPE`) and was verified on the x86_64 AVD with simulated sensor input; a physical-device check is pending. Portrait is not supported because the UI is landscape-only.
