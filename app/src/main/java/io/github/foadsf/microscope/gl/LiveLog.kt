package io.github.foadsf.microscope.gl

import android.os.SystemClock
import android.util.Log
import java.io.File
import kotlin.concurrent.thread

/**
 * Per-frame timing of the live view, for gates G-LIVE and G-SOAK (docs/GATES.md). Off unless the
 * activity is launched with `--ei live_log_s <seconds>`; then it records for that long and writes
 * `<external files>/bench/live_<start>.csv`.
 *
 * Two kinds of rows:
 *  - `cam`: every preview capture result: the sensor timestamp (start of exposure, the camera's
 *    REALTIME = elapsedRealtimeNanos clock) and the exposure time.
 *  - `draw`: every frame the renderer draws: the texture's timestamp (the same sensor timestamp)
 *    and System.nanoTime (CLOCK_MONOTONIC) when drawing started.
 *
 * The header carries the offset boottime − monotonic, so the gate script can put sensor timestamps
 * on SurfaceFlinger's monotonic clock and join each draw to its actual present time from
 * `dumpsys SurfaceFlinger --latency`. Recording costs three array stores per frame.
 */
object LiveLog {
    private const val TAG = "LiveLog"
    private const val CAP = 1 shl 16

    private val kind = ByteArray(CAP)
    private val a = LongArray(CAP)
    private val b = LongArray(CAP)
    @Volatile private var n = 0
    @Volatile private var untilMono = 0L
    @Volatile private var dir: File? = null
    private var startMono = 0L
    private var offsetStart = 0L

    val active: Boolean get() = untilMono != 0L

    fun start(seconds: Int, outDir: File) {
        if (seconds <= 0 || active) return
        dir = outDir
        n = 0
        offsetStart = SystemClock.elapsedRealtimeNanos() - System.nanoTime()
        startMono = System.nanoTime()
        untilMono = startMono + seconds * 1_000_000_000L
        Log.i(TAG, "recording ${seconds}s")
    }

    /** Camera thread: one preview capture result. */
    fun camera(sensorTsNs: Long, exposureNs: Long) = add(0, sensorTsNs, exposureNs)

    /** GL thread: one drawn frame. */
    fun draw(textureTsNs: Long) = add(1, textureTsNs, System.nanoTime())

    @Synchronized
    private fun add(k: Int, x: Long, y: Long) {
        if (!active) return
        val now = System.nanoTime()
        if (now >= untilMono || n >= CAP) {
            finish()
            return
        }
        kind[n] = k.toByte()
        a[n] = x
        b[n] = y
        n++
    }

    private fun finish() {
        untilMono = 0L
        val count = n
        val out = dir ?: return
        val offsetEnd = SystemClock.elapsedRealtimeNanos() - System.nanoTime()
        val k = kind.copyOf(count)
        val x = a.copyOf(count)
        val y = b.copyOf(count)
        thread(name = "LiveLog") {
            runCatching {
                out.mkdirs()
                val f = File(out, "live_$startMono.csv")
                f.bufferedWriter().use { w ->
                    w.write("# boottime_minus_monotonic_ns_start=$offsetStart end=$offsetEnd start_mono_ns=$startMono\n")
                    w.write("kind,sensor_ts_ns,value_ns\n")
                    for (i in 0 until count) {
                        w.write(if (k[i].toInt() == 0) "cam," else "draw,")
                        w.write(x[i].toString()); w.write(","); w.write(y[i].toString()); w.write("\n")
                    }
                }
                Log.i(TAG, "wrote ${f.absolutePath} ($count rows)")
            }.onFailure { Log.e(TAG, "write failed", it) }
        }
    }
}
