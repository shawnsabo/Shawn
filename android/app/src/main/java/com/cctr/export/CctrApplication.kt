package com.cctr.export

import android.app.Application
import com.cctr.export.core.ExportTaskManager
import com.cctr.export.core.MobileResourceReclaimer
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch

class CctrApplication : Application() {
    private val initScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    override fun onCreate() {
        super.onCreate()
        MobileResourceReclaimer.isExportActiveProvider = { ExportTaskManager.state.value.active }
        initScope.launch {
            MobileResourceReclaimer.cleanupOrphanedTempCaches(
                cacheDir = cacheDir,
                isExportActive = ExportTaskManager.state.value.active
            )
        }
    }

    override fun onTrimMemory(level: Int) {
        super.onTrimMemory(level)
        MobileResourceReclaimer.onMemoryTrim(this, level)
    }

    override fun onLowMemory() {
        super.onLowMemory()
        MobileResourceReclaimer.releaseIdleResources(this, "low_memory")
    }
}
