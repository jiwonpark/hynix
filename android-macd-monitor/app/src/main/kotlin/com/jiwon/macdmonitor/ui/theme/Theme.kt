package com.jiwon.macdmonitor.ui.theme

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color

private val TerminalDarkScheme = darkColorScheme(
    primary = TerminalAccent,
    onPrimary = TerminalBg,
    primaryContainer = TerminalSurface,
    onPrimaryContainer = TerminalText,
    secondary = BullBright,
    onSecondary = TerminalBg,
    tertiary = WarnAmber,
    onTertiary = TerminalBg,
    background = TerminalBg,
    onBackground = TerminalText,
    surface = TerminalCard,
    onSurface = TerminalText,
    surfaceVariant = TerminalSurface,
    onSurfaceVariant = TerminalMuted,
    outline = TerminalBorder,
    error = BearBright,
    onError = Color.White,
)

@Composable
fun MACD8StateTheme(
    content: @Composable () -> Unit,
) {
    MaterialTheme(
        colorScheme = TerminalDarkScheme,
        typography = Typography,
        content = content,
    )
}
