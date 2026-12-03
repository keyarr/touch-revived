package dev.touchrevived.app

import android.content.Context
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.test.assertCountEquals
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsOff
import androidx.compose.ui.test.assertIsOn
import androidx.compose.ui.test.isToggleable
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import dev.touchrevived.app.ui.ModsPanel
import dev.touchrevived.app.ui.theme.TouchRevivedTheme
import dev.touchrevived.engine.ApkVariant
import dev.touchrevived.engine.ModSelection
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class ModsPanelTest {
    @get:Rule
    val composeTestRule = createComposeRule()

    private fun copy(id: Int): String = ApplicationProvider.getApplicationContext<Context>().getString(id)

    @Test
    fun hiddenForUnknownAndShowsOnlyCutoutFor137() {
        val variant = mutableStateOf(ApkVariant.UNKNOWN)
        val avoidCutout = mutableStateOf(false)
        composeTestRule.setContent {
            TouchRevivedTheme { ModsPanel(variant.value, ModSelection.NONE, avoidCutout.value) { _, _ -> } }
        }
        composeTestRule.waitForIdle()
        composeTestRule.onAllNodes(isToggleable()).assertCountEquals(0)

        variant.value = ApkVariant.V137
        composeTestRule.waitForIdle()
        composeTestRule.onAllNodes(isToggleable()).assertCountEquals(1)
        composeTestRule.onNodeWithText(copy(R.string.cutout_title)).assertIsDisplayed()
        composeTestRule.onNodeWithText(copy(R.string.cutout_description)).assertIsDisplayed()
        composeTestRule.onAllNodesWithText(copy(R.string.cutout_notice)).assertCountEquals(0)
        composeTestRule.onAllNodesWithText(copy(R.string.mods_notice), substring = true).assertCountEquals(0)

        avoidCutout.value = true
        composeTestRule.waitForIdle()
        composeTestRule.onNodeWithText(copy(R.string.cutout_notice)).assertIsDisplayed()
        composeTestRule.onAllNodesWithText(copy(R.string.mods_notice), substring = true).assertCountEquals(0)
    }

    @Test
    fun visibleFor177WithFourCheckboxes() {
        val mods = mutableStateOf(ModSelection.NONE)
        val avoidCutout = mutableStateOf(false)
        composeTestRule.setContent {
            TouchRevivedTheme { ModsPanel(ApkVariant.V177, mods.value, avoidCutout.value) { _, _ -> } }
        }
        composeTestRule.waitForIdle()
        composeTestRule.onAllNodes(isToggleable()).assertCountEquals(4)
        composeTestRule.onNodeWithText(copy(R.string.mods_title).uppercase()).assertIsDisplayed()
        composeTestRule.onAllNodesWithText(copy(R.string.mods_notice), substring = true).assertCountEquals(0)
        composeTestRule.onAllNodesWithText(copy(R.string.cutout_notice)).assertCountEquals(0)

        mods.value = ModSelection(canvasImport = true)
        avoidCutout.value = true
        composeTestRule.waitForIdle()
        composeTestRule.onNodeWithText("${copy(R.string.mods_notice)} ${copy(R.string.mods_canvas_notice)}").assertIsDisplayed()
        composeTestRule.onNodeWithText(copy(R.string.cutout_notice)).assertIsDisplayed()
    }

    @Test
    fun clickingRowTextTogglesOptionAndShowsNotice() {
        val mods = mutableStateOf(ModSelection())
        val avoidCutout = mutableStateOf(false)
        composeTestRule.setContent {
            TouchRevivedTheme {
                ModsPanel(ApkVariant.V177, mods.value, avoidCutout.value) { kind, enabled ->
                    when (kind) {
                        OptionKind.CANVAS_IMPORT -> mods.value = mods.value.copy(canvasImport = enabled)
                        OptionKind.MORE_LAYERS_4K -> mods.value = mods.value.copy(moreLayers4k = enabled)
                        OptionKind.MAX_ZOOM -> mods.value = mods.value.copy(maxZoom = enabled)
                        OptionKind.AVOID_CUTOUT -> avoidCutout.value = enabled
                    }
                }
            }
        }
        composeTestRule.waitForIdle()
        composeTestRule.onAllNodes(isToggleable()).assertCountEquals(4)

        composeTestRule.onNodeWithText(copy(R.string.mods_canvas_title)).performClick()
        composeTestRule.waitForIdle()
        composeTestRule.onAllNodes(isToggleable())[0].assertIsOn()
        composeTestRule.onNodeWithText("${copy(R.string.mods_notice)} ${copy(R.string.mods_canvas_notice)}").assertIsDisplayed()
        composeTestRule.onAllNodesWithText(copy(R.string.cutout_notice)).assertCountEquals(0)

        composeTestRule.onNodeWithText(copy(R.string.cutout_title)).performClick()
        composeTestRule.waitForIdle()
        composeTestRule.onAllNodes(isToggleable())[3].assertIsOn()
        composeTestRule.onNodeWithText(copy(R.string.cutout_notice)).assertIsDisplayed()
    }

    @Test
    fun eachSwfModShowsItsOwnNotice() {
        val mods = mutableStateOf(ModSelection(moreLayers4k = true))
        composeTestRule.setContent {
            TouchRevivedTheme { ModsPanel(ApkVariant.V177, mods.value, false) { _, _ -> } }
        }
        composeTestRule.waitForIdle()
        composeTestRule.onNodeWithText("${copy(R.string.mods_notice)} ${copy(R.string.mods_layers_notice)}").assertIsDisplayed()
        composeTestRule.onAllNodesWithText(copy(R.string.mods_canvas_notice), substring = true).assertCountEquals(0)

        mods.value = ModSelection(maxZoom = true)
        composeTestRule.waitForIdle()
        composeTestRule.onNodeWithText("${copy(R.string.mods_notice)} ${copy(R.string.mods_zoom_notice)}").assertIsDisplayed()
        composeTestRule.onAllNodesWithText(copy(R.string.mods_canvas_notice), substring = true).assertCountEquals(0)
    }

    @Test
    fun cutoutToggleIsIndependentOfSwfMods() {
        val mods = mutableStateOf(ModSelection())
        val avoidCutout = mutableStateOf(false)
        composeTestRule.setContent {
            TouchRevivedTheme {
                ModsPanel(ApkVariant.V177, mods.value, avoidCutout.value) { kind, enabled ->
                    when (kind) {
                        OptionKind.CANVAS_IMPORT -> mods.value = mods.value.copy(canvasImport = enabled)
                        OptionKind.MORE_LAYERS_4K -> mods.value = mods.value.copy(moreLayers4k = enabled)
                        OptionKind.MAX_ZOOM -> mods.value = mods.value.copy(maxZoom = enabled)
                        OptionKind.AVOID_CUTOUT -> avoidCutout.value = enabled
                    }
                }
            }
        }
        composeTestRule.waitForIdle()
        val boxes = composeTestRule.onAllNodes(isToggleable())
        boxes[3].performClick()
        composeTestRule.waitForIdle()
        boxes[3].assertIsOn()
        boxes[0].assertIsOff()
        boxes[1].assertIsOff()
        boxes[2].assertIsOff()
    }

    @Test
    fun togglesAreIndependent() {
        val current = mutableStateOf(ModSelection())
        composeTestRule.setContent {
            TouchRevivedTheme {
                ModsPanel(ApkVariant.V177, current.value, false) { kind, enabled ->
                    current.value = when (kind) {
                        OptionKind.CANVAS_IMPORT -> current.value.copy(canvasImport = enabled)
                        OptionKind.MORE_LAYERS_4K -> current.value.copy(moreLayers4k = enabled)
                        OptionKind.MAX_ZOOM -> current.value.copy(maxZoom = enabled)
                        OptionKind.AVOID_CUTOUT -> current.value
                    }
                }
            }
        }
        composeTestRule.waitForIdle()
        val boxes = composeTestRule.onAllNodes(isToggleable())
        boxes[0].performClick()
        composeTestRule.waitForIdle()
        boxes[0].assertIsOn()
        boxes[1].assertIsOff()
        boxes[2].assertIsOff()
        boxes[2].performClick()
        composeTestRule.waitForIdle()
        boxes[0].assertIsOn()
        boxes[1].assertIsOff()
        boxes[2].assertIsOn()
    }

    @Test
    fun zoomCopyStatesCeilingAndThatOneToOneWasAlreadyPossible() {
        composeTestRule.setContent {
            TouchRevivedTheme { ModsPanel(ApkVariant.V177, ModSelection.NONE, false) { _, _ -> } }
        }
        composeTestRule.waitForIdle()
        composeTestRule.onNodeWithText(copy(R.string.mods_zoom_title)).assertIsDisplayed()
        val description = copy(R.string.mods_zoom_description)
        composeTestRule.onNodeWithText(description, substring = true).assertIsDisplayed()
        assertTrue(description.contains("1:1 (100%)"))
        assertTrue(description.contains("9600%"))
        assertFalse(description.contains("snap", ignoreCase = true))
        assertFalse(description.contains("encaixe", ignoreCase = true))
        assertFalse(description.contains("pixel a pixel", ignoreCase = true))
    }

    @Test
    fun liveStateReachesHomeScreenAfterImportAndModToggle() {
        val state = mutableStateOf<UiState>(UiState.Home(variant = ApkVariant.V177))
        composeTestRule.setContent {
            TouchRevivedTheme {
                ScreenRouter(
                    state = state.value,
                    reduceMotion = false,
                    onInstall = {},
                    onSave = {},
                    onPick = {},
                    onStart = {},
                    onToggleOption = { _, _ -> },
                    onReset = {},
                )
            }
        }
        composeTestRule.waitForIdle()
        composeTestRule.onAllNodes(isToggleable())[0].assertIsOff()

        state.value = UiState.Home(variant = ApkVariant.V177, importingSource = true)
        composeTestRule.waitForIdle()
        composeTestRule.onNodeWithText(copy(R.string.reading_apk)).assertIsDisplayed()

        state.value = UiState.Home(variant = ApkVariant.V177, mods = ModSelection(canvasImport = true))
        composeTestRule.waitForIdle()
        composeTestRule.onAllNodes(isToggleable())[0].assertIsOn()
        composeTestRule.onAllNodesWithText(copy(R.string.reading_apk)).assertCountEquals(0)

        state.value = UiState.Home(variant = ApkVariant.V177, avoidCutout = true)
        composeTestRule.waitForIdle()
        composeTestRule.onAllNodes(isToggleable())[3].assertIsOn()
    }
}
