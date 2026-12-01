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
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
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
import com.jiwon.macdmonitor.ui.theme.TerminalBorder
import com.jiwon.macdmonitor.ui.theme.TerminalCard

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
            .height(152.dp)
            .clip(RoundedCornerShape(10.dp))
            .background(TerminalCard)
            .border(1.dp, TerminalBorder, RoundedCornerShape(10.dp)),
    ) {
        Canvas(
            modifier = Modifier
                .fillMaxWidth()
                .height(152.dp)
                .pointerInput(orderedStates) {
                    detectTapGestures { offset ->
                        if (size.width > 0 && orderedStates.isNotEmpty()) {
                            val idx = ((offset.x / size.width) * orderedStates.size)
                                .toInt()
                                .coerceIn(0, orderedStates.lastIndex)
                            onSelectState(orderedStates[idx])
                        }
                    }
                },
        ) {
            val w = size.width
            val h = size.height
            val segW = w / orderedStates.size.toFloat()
            val midY = h * 0.52f
            val ampS = h * 0.24f
            val ampH = h * 0.26f

            // 1. Colored phase bands + labels + live TF pins
            orderedStates.forEachIndexed { idx, st ->
                val x = idx * segW
                val accent = Color(st.accentHex)
                val badge = Color(st.badgeHex)
                val isSelected = st == selectedState

                drawRect(
                    color = if (isSelected) accent.copy(alpha = 0.26f) else Color(st.tintHex),
                    topLeft = Offset(x, 0f),
                    size = Size(segW, h),
                )
                if (isSelected) {
                    drawRect(
                        color = accent,
                        topLeft = Offset(x + 1.5f, 1.5f),
                        size = Size(segW - 3f, h - 3f),
                        style = Stroke(width = 3f),
                    )
                }

                // State header (S1..S8)
                val topPad = 6.dp.toPx()
                val lblLayout = textMeasurer.measure(
                    text = "S${st.id}",
                    style = TextStyle(color = accent, fontSize = 11.sp, fontWeight = FontWeight.Bold),
                )
                drawText(
                    textLayoutResult = lblLayout,
                    topLeft = Offset(x + (segW - lblLayout.size.width) / 2f, topPad),
                )

                // Sign code under S#
                val codeLayout = textMeasurer.measure(
                    text = st.code,
                    style = TextStyle(color = accent.copy(alpha = 0.85f), fontSize = 9.sp, fontWeight = FontWeight.Medium),
                )
                drawText(
                    textLayoutResult = codeLayout,
                    topLeft = Offset(x + (segW - codeLayout.size.width) / 2f, topPad + lblLayout.size.height + 1.dp.toPx()),
                )

                // Live TF pill at bottom
                val pins = livePinsByState[st].orEmpty()
                if (pins.isNotEmpty()) {
                    val pinText = pins.joinToString("·") { it.label }
                    val pinLayout = textMeasurer.measure(
                        text = pinText,
                        style = TextStyle(color = Color.White, fontSize = 9.sp, fontWeight = FontWeight.Bold),
                    )
                    val padH = 4.dp.toPx()
                    val pillW = (pinLayout.size.width + padH * 2f).coerceAtMost(segW - 2.dp.toPx())
                    val pillH = pinLayout.size.height + 4.dp.toPx()
                    val px = x + (segW - pillW) / 2f
                    val py = h - pillH - 5.dp.toPx()
                    drawRoundRect(
                        color = badge,
                        topLeft = Offset(px, py),
                        size = Size(pillW, pillH),
                        cornerRadius = CornerRadius(6f, 6f),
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

            // 2. Dashed zero line
            drawLine(
                color = Color.White.copy(alpha = 0.25f),
                start = Offset(0f, midY),
                end = Offset(w, midY),
                strokeWidth = 2f,
                pathEffect = PathEffect.dashPathEffect(floatArrayOf(8f, 8f)),
            )

            // 3. 3-bar Histogram preview showing ΔH slope
            orderedStates.forEachIndexed { idx, st ->
                val cx = idx * segW + segW / 2f
                val step = if (st.dhSign == "+") 0.16f else -0.16f
                val barW = (segW * 0.14f).coerceIn(5f, 12f)
                val gap = barW + 3f
                for (k in -1..1) {
                    val v = st.waveH + k * step
                    val bh = v * ampH
                    val bx = cx + k * gap - barW / 2f
                    val col = if (v >= 0f) Color(0xCC10B981) else Color(0xCCF43F5E)
                    if (bh >= 0f) {
                        drawRect(col, topLeft = Offset(bx, midY - bh), size = Size(barW, bh))
                    } else {
                        drawRect(col, topLeft = Offset(bx, midY), size = Size(barW, -bh))
                    }
                }
            }

            // 4. Signal S curve + dots
            val path = Path()
            orderedStates.forEachIndexed { idx, st ->
                val x = idx * segW + segW / 2f
                val y = midY - st.waveS * ampS
                if (idx == 0) path.moveTo(x, y) else path.lineTo(x, y)
            }
            drawPath(
                path = path,
                color = Color(0xFFF8FAFC),
                style = Stroke(width = 3.5f, cap = StrokeCap.Round, join = StrokeJoin.Round),
            )
            orderedStates.forEachIndexed { idx, st ->
                val x = idx * segW + segW / 2f
                val y = midY - st.waveS * ampS
                val r = if (st == selectedState) 9f else 6.5f
                drawCircle(color = Color(st.accentHex), radius = r, center = Offset(x, y))
                drawCircle(color = Color(0xFFF8FAFC), radius = r, center = Offset(x, y), style = Stroke(width = 2f))
            }
        }
    }
}
