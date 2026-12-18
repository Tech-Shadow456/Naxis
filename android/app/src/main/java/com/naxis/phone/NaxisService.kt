package com.naxis.phone

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL

/** Keeps NAXIS alive in the background and turns NAXIS alerts into real phone notifications. */
class NaxisService : Service() {
    private var worker: Thread? = null
    @Volatile private var running = false

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        createChannels()
        val n = Notification.Builder(this, CH_SVC).setSmallIcon(android.R.drawable.ic_dialog_info)
            .setContentTitle("NAXIS is running").setContentText("Watching the market and your positions")
            .setContentIntent(openApp()).build()
        if (Build.VERSION.SDK_INT >= 29) startForeground(1, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC) else startForeground(1, n)
        if (worker == null) {
            running = true
            worker = Thread { runAll() }.also { it.start() }
        }
        return START_STICKY
    }

    override fun onDestroy() { running = false; super.onDestroy() }

    private fun openApp() = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)

    private fun createChannels() {
        val nm = getSystemService(NotificationManager::class.java)
        // Three gentle channels. The old loud channel is removed. "Soft" uses YOUR phone's own notification tone (change it in Android Settings, Apps, NAXIS).
        try { nm.deleteNotificationChannel("naxis_alerts") } catch (e: Exception) { /* not there */ }
        nm.createNotificationChannel(NotificationChannel(CH_SOFT, "NAXIS alerts (soft sound)", NotificationManager.IMPORTANCE_DEFAULT))
        nm.createNotificationChannel(NotificationChannel(CH_VIB, "NAXIS alerts (vibrate only)", NotificationManager.IMPORTANCE_DEFAULT).apply { setSound(null, null); enableVibration(true) })
        nm.createNotificationChannel(NotificationChannel(CH_QUIET, "NAXIS alerts (silent)", NotificationManager.IMPORTANCE_LOW).apply { setSound(null, null); enableVibration(false) })
        nm.createNotificationChannel(NotificationChannel(CH_SVC, "NAXIS running", NotificationManager.IMPORTANCE_LOW))
    }

    private fun runAll() {
        try {
            val staticDir = File(filesDir, "static")
            copyAssets("static", staticDir)
            if (!Python.isStarted()) Python.start(AndroidPlatform(this))
            Python.getInstance().getModule("android_entry").callAttr("start", filesDir.absolutePath, staticDir.absolutePath)
        } catch (e: Throwable) {
            notifyAlert(999, "NAXIS could not start", e.message ?: e.toString())
            return
        }
        pollAlerts()
    }

    private fun copyAssets(path: String, dest: File) {
        val items = assets.list(path) ?: emptyArray()
        if (items.isEmpty()) {
            dest.parentFile?.mkdirs()
            assets.open(path).use { i -> dest.outputStream().use { o -> i.copyTo(o) } }
        } else {
            dest.mkdirs()
            for (name in items) copyAssets("$path/$name", File(dest, name))
        }
    }

    private fun pollAlerts() {
        val seen = HashSet<Long>()
        var first = true
        while (running) {
            try {
                val c = URL("http://127.0.0.1:8000/api/alerts?unacked=1").openConnection() as HttpURLConnection
                c.connectTimeout = 3000; c.readTimeout = 5000
                val root = JSONObject(c.inputStream.bufferedReader().use { it.readText() })
                val rows = root.getJSONArray("rows")
                val sound = root.optString("sound", "soft")
                val fresh = ArrayList<JSONObject>()
                for (i in rows.length() - 1 downTo 0) {
                    val a = rows.getJSONObject(i)
                    if (seen.add(a.getLong("id")) && !first) fresh.add(a)
                }
                if (fresh.size > 3) {
                    // Many alerts at once (for example a market-wide pump): one summary instead of a wall of notifications.
                    notifyAlert(998, "${fresh.size} new NAXIS alerts", "Latest: " + fresh[fresh.size - 1].getString("title") + ". Open NAXIS to see them all.", sound)
                } else {
                    for (a in fresh) notifyAlert(a.getLong("id").toInt(), a.getString("title"), a.getString("message"), sound)
                }
                first = false
            } catch (e: Exception) { /* server not ready yet; try again */ }
            try { Thread.sleep(5000) } catch (e: InterruptedException) { return }
        }
    }

    private var lastSoundMs = 0L

    private fun notifyAlert(id: Int, title: String, text: String, mode: String = "soft") {
        // At most one sound or buzz every 30 seconds, so several alerts in a row can never sound like a beeping countdown.
        val now = System.currentTimeMillis()
        val channel = when {
            mode == "silent" -> CH_QUIET
            now - lastSoundMs < 30000 -> CH_QUIET
            mode == "vibrate" -> CH_VIB
            else -> CH_SOFT
        }
        if (channel != CH_QUIET) lastSoundMs = now
        val n = Notification.Builder(this, channel).setSmallIcon(android.R.drawable.ic_dialog_alert)
            .setContentTitle(title).setContentText(text).setStyle(Notification.BigTextStyle().bigText(text))
            .setAutoCancel(true).setContentIntent(openApp()).build()
        getSystemService(NotificationManager::class.java).notify(id, n)
    }

    companion object { const val CH_SOFT = "naxis_soft_v2"; const val CH_VIB = "naxis_vibrate_v2"; const val CH_QUIET = "naxis_quiet_v2"; const val CH_SVC = "naxis_service" }
}
