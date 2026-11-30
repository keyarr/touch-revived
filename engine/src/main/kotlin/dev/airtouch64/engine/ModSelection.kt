package dev.airtouch64.engine

data class ModSelection(
    val canvasImport: Boolean = false,
    val moreLayers4k: Boolean = false,
    val maxZoom: Boolean = false,
) {
    companion object {
        val NONE = ModSelection()
    }

    fun enabledLabels(): List<String> = buildList {
        if (canvasImport) add("canvas import")
        if (moreLayers4k) add("more layers")
        if (maxZoom) add("max zoom")
    }
}
