package dev.touchrevived.engine

data class ModSelection(
    val canvasImport: Boolean = false,
    val moreLayers4k: Boolean = false,
    val maxZoom: Boolean = false,
) {
    companion object {
        val NONE = ModSelection()
    }

    fun enabled(): List<ModOption> = buildList {
        if (canvasImport) add(ModOption.CANVAS_IMPORT)
        if (moreLayers4k) add(ModOption.MORE_LAYERS_4K)
        if (maxZoom) add(ModOption.MAX_ZOOM)
    }
}
