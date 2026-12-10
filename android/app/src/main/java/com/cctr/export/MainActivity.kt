package com.cctr.export

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.core.view.WindowCompat
import androidx.lifecycle.viewmodel.compose.viewModel
import com.cctr.export.ui.CctrMinimalTheme
import com.cctr.export.ui.MainScreen
import com.cctr.export.ui.MainViewModel

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent {
            val vm: MainViewModel = viewModel()
            val state by vm.state.collectAsState()
            LaunchedEffect(state.darkMode) {
                val controller = WindowCompat.getInsetsController(window, window.decorView)
                controller.isAppearanceLightStatusBars = !state.darkMode
                controller.isAppearanceLightNavigationBars = !state.darkMode
            }
            CctrMinimalTheme(darkMode = state.darkMode) {
                MainScreen(vm)
            }
        }
    }
}
