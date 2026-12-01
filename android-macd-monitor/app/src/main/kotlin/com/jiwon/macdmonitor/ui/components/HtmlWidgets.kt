package com.jiwon.macdmonitor.ui.components

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.jiwon.macdmonitor.ui.theme.BearRed
import com.jiwon.macdmonitor.ui.theme.BullGreen
import com.jiwon.macdmonitor.ui.theme.HtmlMonoFont
import com.jiwon.macdmonitor.ui.theme.HtmlSansFont
import com.jiwon.macdmonitor.ui.theme.TerminalAccent
import com.jiwon.macdmonitor.ui.theme.TerminalBorder
import com.jiwon.macdmonitor.ui.theme.TerminalCard
import com.jiwon.macdmonitor.ui.theme.TerminalMuted
import com.jiwon.macdmonitor.ui.theme.TerminalSurface
import com.jiwon.macdmonitor.ui.theme.TerminalText

/**
 * Matches CSS: border: 1px solid #334155; border-left: 4px solid <accentColor>; border-radius: <radius>.
 */
@Composable
fun HtmlAccentCard(
    accentColor: Color,
    backgroundColor: Color,
    modifier: Modifier = Modifier,
    accentWidth: Dp = 4.dp,
    cornerRadius: Dp = 9.dp,
    contentPaddingHorizontal: Dp = 11.dp,
    contentPaddingVertical: Dp = 9.dp,
    content: @Composable ColumnScope.() -> Unit,
) {
    val shape = RoundedCornerShape(cornerRadius)
    Row(
        modifier = modifier
            .height(IntrinsicSize.Min)
            .clip(shape)
            .background(backgroundColor)
            .border(1.dp, TerminalBorder, shape),
    ) {
        Box(
            modifier = Modifier
                .fillMaxHeight()
                .width(accentWidth)
                .background(accentColor),
        )
        Column(
            modifier = Modifier
                .weight(1f)
                .padding(horizontal = contentPaddingHorizontal, vertical = contentPaddingVertical),
            content = content,
        )
    }
}

/**
 * Matches CSS `.toggle` segmented control (`background: #1e293b; border: 1px solid #334155; padding: 3px; border-radius: 8px`).
 */
@Composable
fun <T> HtmlToggleGroup(
    options: List<T>,
    selected: T,
    labelOf: (T) -> String,
    onSelect: (T) -> Unit,
    modifier: Modifier = Modifier,
    activeContainerColor: (T) -> Color = { TerminalAccent },
    activeContentColor: (T) -> Color = { TerminalCard },
) {
    Row(
        modifier = modifier
            .clip(RoundedCornerShape(8.dp))
            .background(TerminalSurface)
            .border(1.dp, TerminalBorder, RoundedCornerShape(8.dp))
            .padding(3.dp),
        horizontalArrangement = Arrangement.spacedBy(2.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        options.forEach { option ->
            val active = option == selected
            Box(
                modifier = Modifier
                    .clip(RoundedCornerShape(6.dp))
                    .background(if (active) activeContainerColor(option) else Color.Transparent)
                    .clickable { onSelect(option) }
                    .padding(horizontal = 9.dp, vertical = 5.dp),
                contentAlignment = Alignment.Center,
            ) {
                Text(
                    text = labelOf(option),
                    fontFamily = HtmlSansFont,
                    fontSize = 11.5.sp,
                    fontWeight = FontWeight.SemiBold,
                    color = if (active) activeContentColor(option) else TerminalMuted,
                    maxLines = 1,
                )
            }
        }
    }
}

/**
 * Matches CSS `.btn` (`border: 1px solid #334155; background: #1e293b; color: #f8fafc; border-radius: 6px`).
 */
@Composable
fun HtmlButton(
    label: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    textColor: Color = TerminalText,
    backgroundColor: Color = TerminalSurface,
) {
    Box(
        modifier = modifier
            .clip(RoundedCornerShape(6.dp))
            .background(backgroundColor)
            .border(1.dp, TerminalBorder, RoundedCornerShape(6.dp))
            .clickable(onClick = onClick)
            .padding(horizontal = 10.dp, vertical = 6.dp),
        contentAlignment = Alignment.Center,
    ) {
        Text(
            text = label,
            fontFamily = HtmlSansFont,
            fontSize = 12.sp,
            fontWeight = FontWeight.SemiBold,
            color = textColor,
            maxLines = 1,
        )
    }
}

/**
 * Matches CSS `.pill` (`padding: 2px 8px; border-radius: 5px; font-size: 12px; font-weight: 700; color: #fff`).
 */
@Composable
fun HtmlPill(
    text: String,
    backgroundColor: Color,
    modifier: Modifier = Modifier,
) {
    Box(
        modifier = modifier
            .clip(RoundedCornerShape(5.dp))
            .background(backgroundColor)
            .padding(horizontal = 7.dp, vertical = 2.dp),
        contentAlignment = Alignment.Center,
    ) {
        Text(
            text = text,
            fontFamily = HtmlSansFont,
            fontSize = 11.sp,
            fontWeight = FontWeight.Bold,
            color = Color.White,
            maxLines = 1,
        )
    }
}

/**
 * Matches CSS `.chip` + `.chip-p` (#059669) / `.chip-n` (#e11d48).
 */
@Composable
fun HtmlSignChip(sign: String) {
    val positive = sign == "+"
    Box(
        modifier = Modifier
            .size(width = 21.dp, height = 20.dp)
            .clip(RoundedCornerShape(5.dp))
            .background(if (positive) BullGreen else BearRed),
        contentAlignment = Alignment.Center,
    ) {
        Text(
            text = if (positive) "+" else "−",
            fontFamily = HtmlSansFont,
            fontSize = 12.sp,
            fontWeight = FontWeight.Bold,
            color = Color.White,
        )
    }
}

/**
 * Matches CSS `details.guide` collapsible drawer (`#1e293b`, `1px #334155`, `#38bdf8` chevron).
 */
@Composable
fun HtmlDetailsDrawer(
    title: String,
    hint: String = "Tap to expand",
    expanded: Boolean,
    onToggle: () -> Unit,
    modifier: Modifier = Modifier,
    content: @Composable ColumnScope.() -> Unit,
) {
    val shape = RoundedCornerShape(10.dp)
    Column(
        modifier = modifier
            .fillMaxWidth()
            .clip(shape)
            .background(TerminalSurface)
            .border(1.dp, TerminalBorder, shape),
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .clickable(onClick = onToggle)
                .padding(horizontal = 12.dp, vertical = 10.dp),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Row(
                modifier = Modifier.weight(1f),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                Text(
                    text = if (expanded) "▾" else "▸",
                    fontFamily = HtmlSansFont,
                    fontSize = 13.sp,
                    fontWeight = FontWeight.Bold,
                    color = TerminalAccent,
                )
                Text(
                    text = title,
                    fontFamily = HtmlSansFont,
                    fontSize = 12.5.sp,
                    fontWeight = FontWeight.Bold,
                    color = TerminalText,
                )
            }
            Text(
                text = if (expanded) "Hide" else hint,
                fontFamily = HtmlSansFont,
                fontSize = 11.sp,
                fontWeight = FontWeight.Medium,
                color = TerminalMuted,
            )
        }
        AnimatedVisibility(visible = expanded) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .background(TerminalSurface)
                    .border(width = 0.dp, color = Color.Transparent),
            ) {
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(1.dp)
                        .background(TerminalBorder),
                )
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 12.dp, vertical = 10.dp),
                    content = content,
                )
            }
        }
    }
}

/**
 * Matches CSS `.eq-box` centered monospace formula container.
 */
@Composable
fun HtmlEqBox(
    formula: String,
    modifier: Modifier = Modifier,
) {
    Box(
        modifier = modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(8.dp))
            .background(TerminalCard)
            .border(1.dp, TerminalBorder, RoundedCornerShape(8.dp))
            .padding(horizontal = 10.dp, vertical = 8.dp),
        contentAlignment = Alignment.Center,
    ) {
        Text(
            text = formula,
            fontFamily = HtmlMonoFont,
            fontSize = 12.sp,
            fontWeight = FontWeight.SemiBold,
            color = TerminalText,
        )
    }
}

fun AnnotatedString.Builder.appendHtmlCode(code: String) {
    withStyle(
        SpanStyle(
            fontFamily = HtmlMonoFont,
            fontSize = 11.sp,
            fontWeight = FontWeight.SemiBold,
            color = Color(0xFFE2E8F0),
            background = TerminalCard,
        ),
    ) {
        append(" $code ")
    }
}
