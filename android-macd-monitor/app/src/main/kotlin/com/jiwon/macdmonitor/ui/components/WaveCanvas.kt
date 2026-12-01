package com.jiwon.macdmonitor.ui.components

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.jiwon.macdmonitor.engine.MacdState
import com.jiwon.macdmonitor.engine.Timeframe
import com.jiwon.macdmonitor.ui.theme.HtmlSansFont
import com.jiwon.macdmonitor.ui.theme.TerminalBorder
import com.jiwon.macdmonitor.ui.theme.TerminalCanvasBg
import com.jiwon.macdmonitor.ui.theme.TerminalMuted
import com.jiwon.macdmonitor.ui.theme.TerminalText

/**
 * Interactive 8-State MACD Wave Canvas matching macd_8_states.html drawCanvas() 1:1.
 * Tapping any colored phase band selects that state and updates the footer & table outline.
 */
@Composable
fun WaveCanvas(
    orderedStates: List<MacdState>,
    selectedState: MacdState,
    livePinsByState: Map<MacdState, List<Timeframe>>,
    onSelectState: (MacdState) -> Unit,
    modifier: Modifier = Modifier,
) {
    val textMeasurer = rememberTextMeasurer()

    Box(
        modifier = modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(10.dp))
            .background(TerminalCanvasBg)
            .border(1.dp, TerminalBorder, RoundedCornerShape(10.dp)),
    ) {
        Canvas(
            modifier = Modifier
                .fillMaxWidth()
                .height(152.dp)
                .pointerInput(orderedStates) {
                    detectTapGestures { offset ->
                        if (orderedStates.isNotEmpty() && size.width > 0) {
                            val idx = ((offset.x / size.width) * orderedStates.size)
                                .toInt()
                                .coerceIn(0, orderedStates.lastIndex)
                            onSelectState(orderedStates[idx])
                        }
                    }
                },
        ) {
            if (orderedStates.isEmpty()) return@Canvas
            val w = size.width
            val h = size.height
            val segW = w / orderedStates.size.toFloat()
            val midY = h * 0.525f
            val ampS = h * 0.245f
            val ampH = h * 0.275f

            // 1. Colored phase bands + crisp Roboto headers + live TF pills
            orderedStates.forEachIndexed { idx, st ->
                val x = idx * segW
                val accent = Color(st.accentHex)
                val badge = Color(st.badgeHex)
                val isSelected = st == selectedState

                drawRect(
                    color = if (isSelected) accent.copy(alpha = 0.22f) else Color(st.tintHex),
                    topLeft = Offset(x, 0f),
                    size = Size(segW, h),
                )
                if (isSelected) {
                    val strokeW = 2.dp.toPx()
                    drawRect(
                        color = accent,
                        topLeft = Offset(x + strokeW / 2f, strokeW / 2f),
                        size = Size(segW - strokeW, h - strokeW),
                        style = Stroke(width = strokeW),
                    )
                }

                // State header (S1..S8)
                val topPad = 5.dp.toPx()
                val lblLayout = textMeasurer.measure(
                    text = "S${st.id}",
                    style = TextStyle(
                        fontFamily = HtmlSansFont,
                        color = accent,
                        fontSize = 11.sp,
                        fontWeight = FontWeight.Bold,
                    ),
                )
                drawText(
                    textLayoutResult = lblLayout,
                    topLeft = Offset(x + (segW - lblLayout.size.width) / 2f, topPad),
                )

                // Sign code under S#
                val codeLayout = textMeasurer.measure(
                    text = st.code,
                    style = TextStyle(
                        fontFamily = HtmlSansFont,
                        color = accent.copy(alpha = 0.88f),
                        fontSize = 9.sp,
                        fontWeight = FontWeight.Medium,
                    ),
                )
                drawText(
                    textLayoutResult = codeLayout,
                    topLeft = Offset(
                        x + (segW - codeLayout.size.width) / 2f,
                        topPad + lblLayout.size.height + 1.dp.toPx(),
                    ),
                )

                // Live TF pill at bottom
                val pins = livePinsByState[st].orEmpty()
                if (pins.isNotEmpty()) {
                    val pinText = pins.joinToString("·") { it.label }
                    val pinLayout = textMeasurer.measure(
                        text = pinText,
                        style = TextStyle(
                            fontFamily = HtmlSansFont,
                            color = Color.White,
                            fontSize = 8.5.sp,
                            fontWeight = FontWeight.Bold,
                        ),
                    )
                    val padH = 3.5.dp.toPx()
                    val pillW = (pinLayout.size.width + padH * 2f).coerceAtMost(segW - 2.dp.toPx())
                    val pillH = pinLayout.size.height + 3.dp.toPx()
                    val px = x + (segW - pillW) / 2f
                    val py = h - pillH - 4.dp.toPx()
                    drawRoundRect(
                        color = badge,
                        topLeft = Offset(px, py),
                        size = Size(pillW, pillH),
                        cornerRadius = CornerRadius(4.dp.toPx(), 4.dp.toPx()),
                    )
                    drawText(
                        textLayoutResult = pinLayout,
                        topLeft = Offset(
                            x + (segW - pinLayout.size.width) / 2f,
                            py + (pillH - pinLayout.size.height) / 2f,
                        ),
                    )
                }
            }

            // 2. Dashed zero line + left "0" label (matches HTML drawCanvas lines 750-762)
            drawLine(
                color = TerminalText.copy(alpha = 0.24f),
                start = Offset(0f, midY),
                end = Offset(w, midY),
                strokeWidth = 1.2.dp.toPx(),
                pathEffect = PathEffect.dashPathEffect(floatArrayOf(4.dp.toPx(), 4.dp.toPx())),
            )
            val zeroLayout = textMeasurer.measure(
                text = "0",
                style = TextStyle(
                    fontFamily = HtmlSansFont,
                    color = TerminalMuted,
                    fontSize = 10.sp,
                    fontWeight = FontWeight.Medium,
                ),
            )
            drawText(
                textLayoutResult = zeroLayout,
                topLeft = Offset(4.dp.toPx(), midY - zeroLayout.size.height - 2.dp.toPx()),
            )

            // 3. 3-bar Histogram preview showing ΔH slope
            orderedStates.forEachIndexed { idx, st ->
                val cx = idx * segW + segW / 2f
                val step = if (st.dhSign == "+") 0.16f else -0.16f
                val barW = (segW * 0.14f).coerceIn(3.dp.toPx(), 7.dp.toPx())
                val gap = barW + 2.dp.toPx()
                listOf(-1, 0, 1).forEach { k ->
                    val v = st.waveH + k * step
                    val bh = v * ampH
                    val bx = cx + k * gap - barW / 2f
                    val barColor = if (v >= 0f) Color(0xCC10B981) else Color(0xCCF43F5E)
                    if (bh >= 0f) {
                        drawRect(color = barColor, topLeft = Offset(bx, midY - bh), size = Size(barW, bh))
                    } else {
                        drawRect(color = barColor, topLeft = Offset(bx, midY), size = Size(barW, -bh))
                    }
                }
            }

            // 4. Signal (S) curve polyline
            val path = Path()
            orderedStates.forEachIndexed { idx, st ->
                val x = idx * segW + segW / 2f
                val y = midY - st.waveS * ampS
                if (idx == 0) path.moveTo(x, y) else path.lineTo(x, y)
            }
            drawPath(path = path, color = TerminalText, style = Stroke(width = 2.2.dp.toPx()))

            // 5. Phase anchor nodes
            orderedStates.forEachIndexed { idx, st ->
                val x = idx * segW + segW / 2f
                val y = midY - st.waveS * ampS
                val r = if (st == selectedState) 5.5.dp.toPx() else 4.dp.toPx()
                drawCircle(color = Color(st.accentHex), radius = r, center = Offset(x, y))
                drawCircle(
                    color = TerminalText,
                    radius = r,
                    center = Offset(x, y),
                    style = Stroke(width = 1.5.dp.toPx()),
                )
            }
        }
    }
}
