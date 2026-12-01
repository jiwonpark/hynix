package com.jiwon.macdmonitor.ui.theme

import androidx.compose.ui.graphics.Color

// Exact macd_8_states.html palette
val TerminalBg = Color(0xFF0B1120)       // --background
val TerminalCard = Color(0xFF0F172A)     // --card
val TerminalSurface = Color(0xFF1E293B)  // --content
val TerminalCanvasBg = Color(0xFF111827) // .canvas-wrap
val TerminalBorder = Color(0xFF334155)   // --border
val TerminalRowDivider = Color(0xFF1E293B)
val TerminalText = Color(0xFFF8FAFC)     // --foreground
val TerminalMuted = Color(0xFF94A3B8)    // --muted-foreground
val TerminalAccent = Color(0xFF38BDF8)   // --primary

val BullGreen = Color(0xFF059669)        // .chip-p
val BullBright = Color(0xFF34D399)       // S3 accent
val BullBorder = Color(0xFF10B981)       // LONG playbook left accent
val BearRed = Color(0xFFE11D48)          // .chip-n
val BearBright = Color(0xFFF87171)       // S7 accent
val BearBorder = Color(0xFFEF4444)       // SHORT playbook left accent
val WarnAmber = Color(0xFFF59E0B)        // TRANSITION accent
val WarnGold = Color(0xFFFBBF24)         // S4 accent
val LimeAccent = Color(0xFFA3E635)       // S6 / Clean Flip-Over accent
val TealAccent = Color(0xFF14B8A6)       // Layer 0 Long-Only accent

// Template aliases
val primaryDark = TerminalAccent
val primaryContainerDark = TerminalSurface
val secondaryDark = BullBright
val tertiaryDark = WarnAmber
val primaryLight = Color(0xFF0284C7)
val primaryContainerLight = Color(0xFFE0F2FE)
val secondaryLight = BullGreen
val tertiaryLight = WarnAmber
