package com.vision.remote.widget

import android.annotation.SuppressLint
import android.app.PendingIntent
import android.os.Build
import android.service.quicksettings.Tile
import android.service.quicksettings.TileService
import com.vision.remote.core.Destination

/** Message Vision among the Quick Settings: the app, ready to type. */
class MessageTile : TileService() {
    override fun onStartListening() {
        qsTile?.run {
            state = Tile.STATE_INACTIVE  // a button, with nothing to be on
            updateTile()
        }
    }

    override fun onClick() = unlockAndRun {
        val open = opening(this, Destination.Compose)
        if (Build.VERSION.SDK_INT >= 34) startActivityAndCollapse(PendingIntent.getActivity(this, 0, open, PendingIntent.FLAG_IMMUTABLE)) else collapse(open)
    }

    @SuppressLint("StartActivityAndCollapseDeprecated")
    @Suppress("DEPRECATION")
    private fun collapse(open: android.content.Intent) = startActivityAndCollapse(open)
}
