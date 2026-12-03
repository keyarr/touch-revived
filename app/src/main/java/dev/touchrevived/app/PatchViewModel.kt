package dev.touchrevived.app

import android.app.Application
import android.net.Uri
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import dev.touchrevived.engine.ApkVariant
import dev.touchrevived.engine.BundleHeader
import dev.touchrevived.engine.ModSelection
import dev.touchrevived.engine.ModsWithoutLicenseException
import dev.touchrevived.engine.PatchEvent
import dev.touchrevived.engine.PatchResult
import dev.touchrevived.engine.SourceInspection
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File

data class BundleSelection(val file: File, val name: String, val header: BundleHeader)
data class SourceSelection(val file: File, val name: String, val inspection: SourceInspection)

enum class OptionKind { CANVAS_IMPORT, MORE_LAYERS_4K, MAX_ZOOM, AVOID_CUTOUT }

sealed interface UiState {
    data object Loading : UiState
    data class Home(
        val bundles: List<BundleSelection> = emptyList(),
        val bundle: BundleSelection? = null,
        val source: SourceSelection? = null,
        val importingSource: Boolean = false,
        val error: String? = null,
        val variant: ApkVariant = ApkVariant.UNKNOWN,
        val mods: ModSelection = ModSelection.NONE,
        val avoidCutout: Boolean = false,
    ) : UiState
    data class Running(val header: BundleHeader, val currentStep: String?, val completed: Set<String>, val log: List<String>) : UiState
    data class Done(val result: PatchResult) : UiState
    data class Failed(val message: String, val log: List<String>, val diagnostic: String) : UiState
}

class PatchViewModel(application: Application) : AndroidViewModel(application) {
    private val repository = PatchRepository(application)
    var state by mutableStateOf<UiState>(UiState.Loading)
        private set

    init { reset() }

    fun importSource(uri: Uri) {
        val home = state as? UiState.Home ?: return
        state = home.copy(importingSource = true, error = null)
        viewModelScope.launch {
            val result = runCatching { withContext(Dispatchers.IO) {
                val name = repository.displayName(uri)
                val file = repository.importSource(uri, name)
                val bundle = repository.selectBundle(file, home.bundles)
                    ?: home.bundles.firstOrNull()
                    ?: error("Embedded bundles are unavailable")
                val inspection = repository.inspect(file, bundle.header)
                Triple(file, name to inspection, bundle)
            } }
            state = result.fold(
                { (file, details, bundle) ->
                    val (name, inspection) = details
                    val sourceChanged = home.source?.inspection?.sha256 != inspection.sha256
                    home.copy(
                        source = SourceSelection(file, name, inspection),
                        bundle = bundle,
                        importingSource = false,
                        variant = ApkVariant.detectVariant(inspection.sha256),
                        mods = if (sourceChanged) ModSelection.NONE else home.mods,
                        avoidCutout = if (sourceChanged) false else home.avoidCutout,
                    )
                },
                { error ->
                    home.copy(
                        importingSource = false,
                        error = if (error is dev.touchrevived.engine.PatchException) {
                            errorText(getApplication(), error)
                        } else {
                            getApplication<Application>().getString(
                                R.string.invalid_bundle_details,
                                error.message ?: getApplication<Application>().getString(R.string.import_failed),
                            )
                        },
                    )
                },
            )
        }
    }

    fun setOption(kind: OptionKind, enabled: Boolean) {
        val home = state as? UiState.Home ?: return
        when (kind) {
            OptionKind.CANVAS_IMPORT, OptionKind.MORE_LAYERS_4K, OptionKind.MAX_ZOOM -> {
                if (home.variant != ApkVariant.V177) return
                val mods = when (kind) {
                    OptionKind.CANVAS_IMPORT -> home.mods.copy(canvasImport = enabled)
                    OptionKind.MORE_LAYERS_4K -> home.mods.copy(moreLayers4k = enabled)
                    OptionKind.MAX_ZOOM -> home.mods.copy(maxZoom = enabled)
                    OptionKind.AVOID_CUTOUT -> return
                }
                state = home.copy(mods = mods)
            }
            OptionKind.AVOID_CUTOUT -> {
                if (home.variant != ApkVariant.V137 && home.variant != ApkVariant.V177) return
                state = home.copy(avoidCutout = enabled)
            }
        }
    }

    fun start() {
        val home = state as? UiState.Home ?: return
        val source = home.source ?: return
        val bundle = home.bundle ?: return
        val header = bundle.header
        state = UiState.Running(header, null, emptySet(), emptyList())
        viewModelScope.launch {
            val app = getApplication<Application>()
            val log = mutableListOf<LogEntry>()
            val completed = mutableSetOf<String>()
            var current: String? = null
            try {
                val identity = withContext(Dispatchers.IO) { repository.identity() }
                val result = withContext(Dispatchers.IO) {
                    repository.patch(source.file, bundle.file, identity, home.mods, home.avoidCutout) { event ->
                        when (event) {
                            is PatchEvent.Step -> when (event.state) {
                                PatchEvent.Step.State.RUNNING -> {
                                    current = event.id
                                    val technical = header.steps.firstOrNull { it.id == event.id }?.name ?: event.id
                                    log += LogEntry(stepTitleRes(event.id)?.let { app.getString(it) } ?: technical, technical)
                                }
                                PatchEvent.Step.State.DONE -> { completed += event.id; current = null }
                                PatchEvent.Step.State.FAILED -> current = null
                            }
                            is PatchEvent.Message -> log += logEntry(app, event.code, event.args)
                            is PatchEvent.Progress -> Unit
                        }
                        val lines = log.map { it.text }; val done = completed.toSet(); val active = current
                        viewModelScope.launch { state = UiState.Running(header, active, done, lines) }
                    }
                }
                state = UiState.Done(result)
            } catch (error: Exception) {
                val message = if (error is ModsWithoutLicenseException) {
                    app.getString(R.string.mods_without_license)
                } else {
                    errorText(app, error)
                }
                val entries = log.toList()
                state = UiState.Failed(
                    message = message,
                    log = entries.map { it.text },
                    diagnostic = patchDiagnostic(app.getString(R.string.diagnostic_label), error, entries),
                )
            }
        }
    }

    fun reset() {
        state = UiState.Loading
        viewModelScope.launch {
            val bundles = withContext(Dispatchers.IO) { repository.loadSavedBundles() }
            state = UiState.Home(bundles = bundles, bundle = bundles.firstOrNull())
        }
    }
}
