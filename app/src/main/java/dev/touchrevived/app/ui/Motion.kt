package dev.touchrevived.app.ui

import android.provider.Settings
import androidx.compose.animation.core.CubicBezierEasing
import androidx.compose.animation.core.EaseOut
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.FiniteAnimationSpec
import androidx.compose.animation.core.tween
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.platform.LocalContext

object Motion {
    const val PANEL_DURATION_MS = 200
    const val CHECK_DURATION_MS = 160
    const val COLOR_DURATION_MS = 140
    const val PRESS_DURATION_MS = 90
    const val SCREEN_DURATION_MS = 240

    val PanelEasing = CubicBezierEasing(0.22f, 1f, 0.36f, 1f)

    fun <T> panelSpec(): FiniteAnimationSpec<T> = tween(PANEL_DURATION_MS, easing = PanelEasing)
    fun <T> checkSpec(): FiniteAnimationSpec<T> = tween(CHECK_DURATION_MS, easing = FastOutSlowInEasing)
    fun <T> colorSpec(): FiniteAnimationSpec<T> = tween(COLOR_DURATION_MS)
    fun <T> pressSpec(): FiniteAnimationSpec<T> = tween(PRESS_DURATION_MS, easing = EaseOut)
    fun screenSpec(): FiniteAnimationSpec<Float> = tween(SCREEN_DURATION_MS)
}

@Composable
fun rememberReduceMotion(): Boolean {
    val context = LocalContext.current
    return remember(context) {
        val resolver = context.contentResolver
        val animationScale = Settings.Global.getFloat(resolver, Settings.Global.ANIMATOR_DURATION_SCALE, 1f)
        val transitionScale = Settings.Global.getFloat(resolver, Settings.Global.TRANSITION_ANIMATION_SCALE, 1f)
        animationScale == 0f || transitionScale == 0f
    }
}
