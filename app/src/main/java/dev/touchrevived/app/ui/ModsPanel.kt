package dev.touchrevived.app.ui

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.EnterTransition
import androidx.compose.animation.ExitTransition
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.snap
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.expandVertically
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CheckboxDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import dev.touchrevived.app.OptionKind
import dev.touchrevived.app.R
import dev.touchrevived.app.ui.theme.AdobeCyan
import dev.touchrevived.app.ui.theme.DarkroomBorder
import dev.touchrevived.app.ui.theme.DarkroomCard
import dev.touchrevived.app.ui.theme.DarkroomPanel
import dev.touchrevived.app.ui.theme.DarkroomVoid
import dev.touchrevived.app.ui.theme.StatusError
import dev.touchrevived.app.ui.theme.StatusErrorBg
import dev.touchrevived.app.ui.theme.TextMuted
import dev.touchrevived.engine.ApkVariant
import dev.touchrevived.engine.ModSelection

private data class OptionRow(
    val kind: OptionKind,
    val title: Int,
    val description: Int,
    val checked: Boolean,
)

@Composable
fun ModsPanel(
    variant: ApkVariant,
    mods: ModSelection,
    avoidCutout: Boolean,
    onToggle: (OptionKind, Boolean) -> Unit,
) {
    val reduceMotion = rememberReduceMotion()
    val density = LocalDensity.current
    val shape = RoundedCornerShape(6.dp)
    val swfRows = variant == ApkVariant.V177
    val cutoutRow = variant == ApkVariant.V137 || variant == ApkVariant.V177
    val rows = buildList {
        if (swfRows) {
            add(OptionRow(OptionKind.CANVAS_IMPORT, R.string.mods_canvas_title, R.string.mods_canvas_description, mods.canvasImport))
            add(OptionRow(OptionKind.MORE_LAYERS_4K, R.string.mods_layers_title, R.string.mods_layers_description, mods.moreLayers4k))
            add(OptionRow(OptionKind.MAX_ZOOM, R.string.mods_zoom_title, R.string.mods_zoom_description, mods.maxZoom))
        }
        if (cutoutRow) {
            add(OptionRow(OptionKind.AVOID_CUTOUT, R.string.cutout_title, R.string.cutout_description, avoidCutout))
        }
    }
    AnimatedVisibility(
        visible = rows.isNotEmpty(),
        enter = if (reduceMotion) EnterTransition.None else {
            fadeIn(animationSpec = Motion.panelSpec()) +
                slideInVertically(
                    animationSpec = Motion.panelSpec(),
                    initialOffsetY = { with(density) { 6.dp.roundToPx() } },
                ) +
                expandVertically(animationSpec = Motion.panelSpec(), expandFrom = Alignment.Top)
        },
        exit = if (reduceMotion) ExitTransition.None else fadeOut(animationSpec = Motion.panelSpec()),
    ) {
        Surface(
            modifier = Modifier.fillMaxWidth().border(1.dp, DarkroomBorder, shape),
            shape = shape,
            color = DarkroomPanel,
        ) {
            Column(
                Modifier.fillMaxWidth().padding(16.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                Text(
                    stringResource(R.string.mods_title).uppercase(),
                    style = MaterialTheme.typography.titleMedium,
                    fontWeight = FontWeight.SemiBold,
                )
                rows.forEach { row ->
                    OptionRowView(row, reduceMotion) { onToggle(row.kind, it) }
                }
                val activeModNotices = if (swfRows) {
                    buildList {
                        if (mods.canvasImport) add(R.string.mods_canvas_notice)
                        if (mods.moreLayers4k) add(R.string.mods_layers_notice)
                        if (mods.maxZoom) add(R.string.mods_zoom_notice)
                    }
                } else {
                    emptyList()
                }
                if (activeModNotices.isNotEmpty()) {
                    val prefix = stringResource(R.string.mods_notice)
                    val details = activeModNotices.map { stringResource(it) }
                    val noticeText = if (details.size == 1) {
                        "$prefix ${details.single()}"
                    } else {
                        "$prefix\n${details.joinToString("\n")}"
                    }
                    Notice(noticeText)
                }
                if (cutoutRow && avoidCutout) {
                    Notice(R.string.cutout_notice)
                }
            }
        }
    }
}

@Composable
private fun Notice(text: Int) {
    Notice(stringResource(text))
}

@Composable
private fun Notice(text: String) {
    Surface(color = StatusErrorBg, shape = RoundedCornerShape(4.dp)) {
        Text(
            text,
            Modifier.fillMaxWidth().padding(10.dp),
            style = MaterialTheme.typography.bodySmall,
            color = StatusError,
        )
    }
}

@Composable
private fun OptionRowView(
    row: OptionRow,
    reduceMotion: Boolean,
    onCheckedChange: (Boolean) -> Unit,
) {
    val title = row.title
    val description = row.description
    val checked = row.checked
    val tint by animateColorAsState(
        targetValue = if (checked) DarkroomBorder else DarkroomCard,
        animationSpec = if (reduceMotion) snap<Color>() else Motion.colorSpec(),
        label = "modRowTint",
    )
    val alpha by animateFloatAsState(
        targetValue = if (checked) 1f else 0.82f,
        animationSpec = if (reduceMotion) snap<Float>() else Motion.checkSpec(),
        label = "modCheckAlpha",
    )
    val scale by animateFloatAsState(
        targetValue = if (checked || reduceMotion) 1f else 0.7f,
        animationSpec = Motion.checkSpec(),
        label = "modCheckScale",
    )
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .background(tint)
            .toggleable(value = checked, role = Role.Checkbox, onValueChange = onCheckedChange)
            .padding(horizontal = 8.dp, vertical = 4.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        androidx.compose.foundation.layout.Box(
            Modifier.graphicsLayer(alpha = alpha, scaleX = scale, scaleY = scale),
        ) {
            Checkbox(
                checked = checked,
                onCheckedChange = null,
                colors = CheckboxDefaults.colors(
                    checkedColor = AdobeCyan,
                    uncheckedColor = TextMuted,
                    checkmarkColor = DarkroomVoid,
                ),
            )
        }
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
            Text(stringResource(title), style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.SemiBold)
            Text(
                stringResource(description),
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
    }
}
