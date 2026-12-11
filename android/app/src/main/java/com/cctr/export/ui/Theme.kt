package com.cctr.export.ui

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp

/**
 * 知卷 · AI 备考工坊（ZhiJuan Studio · Editorial Atelier）浅色与深色双主题色彩规范。
 */
object CctrColors {
    var isDark by mutableStateOf(false)
        private set

    fun updateDarkMode(dark: Boolean) {
        isDark = dark
    }

    val BgCanvas: Color get() = if (isDark) Color(0xFF111413) else Color(0xFFF4F3EF)
    val BgSurface: Color get() = if (isDark) Color(0xFF191D1B) else Color(0xFFFFFFFF)
    val BgSheetSoft: Color get() = if (isDark) Color(0xFF151917) else Color(0xFFFAF9F6)
    val BgSubtle: Color get() = if (isDark) Color(0xFF222825) else Color(0xFFEAE7E0)
    val BorderHairline: Color get() = if (isDark) Color(0xFF2B322F) else Color(0xFFE2DFD7)
    val LineStrong: Color get() = if (isDark) Color(0xFF3A4440) else Color(0xFFCBC7BD)

    val InkPrimary: Color get() = if (isDark) Color(0xFFF3F2EE) else Color(0xFF141413)
    val InkSecondary: Color get() = if (isDark) Color(0xFFB3B0A8) else Color(0xFF57544E)
    val InkMuted: Color get() = if (isDark) Color(0xFF7D827E) else Color(0xFF8A867E)

    val AccentSeal: Color get() = if (isDark) Color(0xFFE8604C) else Color(0xFFC83E2B)
    val AccentSealSoft: Color get() = if (isDark) Color(0xFF331C19) else Color(0xFFFAF0EE)
    val StatusOk: Color get() = if (isDark) Color(0xFF34BC8C) else Color(0xFF1E6B4E)
    val StatusOkSoft: Color get() = if (isDark) Color(0xFF152C24) else Color(0xFFEDF5F1)
}

@Composable
fun CctrMinimalTheme(darkMode: Boolean = false, content: @Composable () -> Unit) {
    CctrColors.updateDarkMode(darkMode)
    val scheme = if (darkMode) {
        darkColorScheme(
            primary = CctrColors.InkPrimary,
            onPrimary = Color(0xFF121514),
            primaryContainer = CctrColors.BgSubtle,
            onPrimaryContainer = CctrColors.InkPrimary,
            secondary = CctrColors.StatusOk,
            onSecondary = Color(0xFF081C15),
            background = CctrColors.BgCanvas,
            onBackground = CctrColors.InkPrimary,
            surface = CctrColors.BgSurface,
            onSurface = CctrColors.InkPrimary,
            surfaceVariant = CctrColors.BgSubtle,
            onSurfaceVariant = CctrColors.InkSecondary,
            outline = CctrColors.BorderHairline,
            error = CctrColors.AccentSeal
        )
    } else {
        lightColorScheme(
            primary = CctrColors.InkPrimary,
            onPrimary = CctrColors.BgSheetSoft,
            primaryContainer = CctrColors.BgSubtle,
            onPrimaryContainer = CctrColors.InkPrimary,
            secondary = CctrColors.StatusOk,
            onSecondary = Color.White,
            background = CctrColors.BgCanvas,
            onBackground = CctrColors.InkPrimary,
            surface = CctrColors.BgSurface,
            onSurface = CctrColors.InkPrimary,
            surfaceVariant = CctrColors.BgSubtle,
            onSurfaceVariant = CctrColors.InkSecondary,
            outline = CctrColors.BorderHairline,
            error = CctrColors.AccentSeal
        )
    }
    val typography = Typography(
        titleLarge = TextStyle(fontSize = 20.sp, fontWeight = FontWeight.SemiBold, color = CctrColors.InkPrimary),
        titleMedium = TextStyle(fontSize = 15.sp, fontWeight = FontWeight.SemiBold, color = CctrColors.InkPrimary),
        bodyMedium = TextStyle(fontSize = 13.sp, fontWeight = FontWeight.Normal, color = CctrColors.InkPrimary),
        labelMedium = TextStyle(fontSize = 12.sp, fontWeight = FontWeight.Medium, color = CctrColors.InkSecondary),
        labelSmall = TextStyle(fontSize = 11.sp, fontWeight = FontWeight.Normal, color = CctrColors.InkMuted)
    )
    MaterialTheme(
        colorScheme = scheme,
        typography = typography,
        content = content
    )
}
