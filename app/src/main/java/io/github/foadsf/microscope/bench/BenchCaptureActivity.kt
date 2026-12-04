package io.github.foadsf.microscope.bench

import android.annotation.SuppressLint
import android.app.Activity
import android.graphics.ImageFormat
import android.hardware.camera2.CameraCaptureSession
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraDevice
import android.hardware.camera2.CameraManager
import android.hardware.camera2.CameraMetadata
import android.hardware.camera2.CaptureRequest
import android.hardware.camera2.CaptureResult
import android.hardware.camera2.DngCreator
import android.hardware.camera2.TotalCaptureResult
import android.media.Image
import android.media.ImageReader
import android.os.Bundle
import android.os.Handler
import android.os.HandlerThread
import android.util.Log
import android.view.Surface
import android.view.WindowManager
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.util.concurrent.ArrayBlockingQueue
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread

/**
 * Gate-run capture (docs/GATES.md), declared only in the debug and bench manifests, never in a
 * release. It opens a camera with no preview, focuses, holds that focus with AF off, locks
 * exposure, and captures a burst of full-resolution frames, each as a RAW16 DNG and as the YUV
 * luma plane (8-bit PGM, lossless), with no edge enhancement or noise reduction, and OIS off. Every
 * frame's capture result goes to `frames.json`. Output:
 * `<external files>/bench/capture/<tag>/`.
 *
 *     am start -n <pkg>/io.github.foadsf.microscope.bench.BenchCaptureActivity \
 *         --es tag scale1 --ei count 3 --ef focus -1 [--es camera 0] [--ez raw true] [--ez ois false]
 *
 * `focus` is in diopters; −1 runs one autofocus scan first and holds where it lands. The log line
 * `BenchCapture done <dir>` (or `BenchCapture failed`) ends the run.
 */
class BenchCaptureActivity : Activity() {
    private lateinit var thread: HandlerThread
    private lateinit var handler: Handler

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setShowWhenLocked(true)
        setTurnScreenOn(true)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        thread = HandlerThread("bench").apply { start() }
        handler = Handler(thread.looper)
        val args = Args(
            tag = intent.getStringExtra("tag") ?: "capture",
            cameraId = intent.getStringExtra("camera") ?: "0",
            count = intent.getIntExtra("count", 3).coerceIn(1, 16),
            focus = intent.getFloatExtra("focus", -1f),
            raw = intent.getBooleanExtra("raw", true),
            ois = intent.getBooleanExtra("ois", false),
            exposureNs = intent.getLongExtra("exposure_ns", 0L),
            iso = intent.getIntExtra("iso", 0),
        )
        thread(name = "bench-run") {
            val dir = File(getExternalFilesDir(null), "bench/capture/${args.tag}")
            try {
                run(args, dir)
                Log.i(TAG, "BenchCapture done ${dir.absolutePath}")
            } catch (t: Throwable) {
                Log.e(TAG, "BenchCapture failed", t)
            } finally {
                runOnUiThread { finish() }
            }
        }
    }

    override fun onDestroy() {
        thread.quitSafely()
        super.onDestroy()
    }

    private data class Args(
        val tag: String, val cameraId: String, val count: Int, val focus: Float, val raw: Boolean,
        val ois: Boolean, val exposureNs: Long, val iso: Int,
    )

    @SuppressLint("MissingPermission")
    private fun run(a: Args, dir: File) {
        dir.mkdirs()
        dir.listFiles()?.forEach { it.delete() }
        val manager = getSystemService(CameraManager::class.java)
        val chars = manager.getCameraCharacteristics(a.cameraId)
        val active = chars.get(CameraCharacteristics.SENSOR_INFO_ACTIVE_ARRAY_SIZE)!!
        val map = chars.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP)!!
        val yuvSize = map.getOutputSizes(ImageFormat.YUV_420_888).maxByOrNull { it.width.toLong() * it.height }!!
        val rawSize = if (a.raw) map.getOutputSizes(ImageFormat.RAW_SENSOR)?.maxByOrNull { it.width.toLong() * it.height } else null

        val yuvQ = ArrayBlockingQueue<Image>(a.count + 2)
        val rawQ = ArrayBlockingQueue<Image>(a.count + 2)
        val results = ArrayBlockingQueue<TotalCaptureResult>(a.count + 2)
        val collectingFlag = java.util.concurrent.atomic.AtomicBoolean(false)
        val yuvReader = ImageReader.newInstance(yuvSize.width, yuvSize.height, ImageFormat.YUV_420_888, a.count + 3)
        yuvReader.setOnImageAvailableListener({ r ->
            val img = r.acquireNextImage() ?: return@setOnImageAvailableListener
            if (collectingFlag.get() && yuvQ.offer(img)) Unit else img.close()
        }, handler)
        val rawReader = rawSize?.let { ImageReader.newInstance(it.width, it.height, ImageFormat.RAW_SENSOR, a.count + 3) }
        rawReader?.setOnImageAvailableListener({ r ->
            val img = r.acquireNextImage() ?: return@setOnImageAvailableListener
            if (collectingFlag.get() && rawQ.offer(img)) Unit else img.close()
        }, handler)

        val device = openCamera(manager, a.cameraId)
        try {
            val surfaces = listOfNotNull(yuvReader.surface, rawReader?.surface)
            val session = createSession(device, surfaces)
            var last: TotalCaptureResult? = null
            val cb = object : CameraCaptureSession.CaptureCallback() {
                override fun onCaptureCompleted(s: CameraCaptureSession, r: CaptureRequest, t: TotalCaptureResult) {
                    last = t
                    if (collectingFlag.get() && r.tag == "still") results.offer(t)
                }
            }
            fun base(template: Int) = device.createCaptureRequest(template).apply {
                addTarget(yuvReader.surface)
                set(CaptureRequest.LENS_OPTICAL_STABILIZATION_MODE,
                    if (a.ois) CameraMetadata.LENS_OPTICAL_STABILIZATION_MODE_ON else CameraMetadata.LENS_OPTICAL_STABILIZATION_MODE_OFF)
            }
            // 1. Converge AE/AWB, and focus.
            val preview = base(CameraDevice.TEMPLATE_PREVIEW)
            var focus = a.focus
            if (focus < 0f) {
                preview.set(CaptureRequest.CONTROL_AF_MODE, CameraMetadata.CONTROL_AF_MODE_AUTO)
                session.setRepeatingRequest(preview.build(), cb, handler)
                Thread.sleep(1200)
                val trig = base(CameraDevice.TEMPLATE_PREVIEW).apply {
                    set(CaptureRequest.CONTROL_AF_MODE, CameraMetadata.CONTROL_AF_MODE_AUTO)
                    set(CaptureRequest.CONTROL_AF_TRIGGER, CameraMetadata.CONTROL_AF_TRIGGER_START)
                }
                session.capture(trig.build(), cb, handler)
                val t0 = System.nanoTime()
                while (System.nanoTime() - t0 < 4_000_000_000L) {
                    val st = last?.get(CaptureResult.CONTROL_AF_STATE)
                    if (st == CameraMetadata.CONTROL_AF_STATE_FOCUSED_LOCKED || st == CameraMetadata.CONTROL_AF_STATE_NOT_FOCUSED_LOCKED) break
                    Thread.sleep(30)
                }
                focus = last?.get(CaptureResult.LENS_FOCUS_DISTANCE) ?: 0f
                Log.i(TAG, "autofocus landed at $focus D (state ${last?.get(CaptureResult.CONTROL_AF_STATE)})")
            }
            // 2. Hold focus with AF off, lock AE/AWB, wait for the lens to settle.
            preview.set(CaptureRequest.CONTROL_AF_MODE, CameraMetadata.CONTROL_AF_MODE_OFF)
            preview.set(CaptureRequest.LENS_FOCUS_DISTANCE, focus)
            if (a.exposureNs > 0 && a.iso > 0) {
                preview.set(CaptureRequest.CONTROL_AE_MODE, CameraMetadata.CONTROL_AE_MODE_OFF)
                preview.set(CaptureRequest.SENSOR_EXPOSURE_TIME, a.exposureNs)
                preview.set(CaptureRequest.SENSOR_SENSITIVITY, a.iso)
            }
            session.setRepeatingRequest(preview.build(), cb, handler)
            Thread.sleep(800)
            preview.set(CaptureRequest.CONTROL_AE_LOCK, true)
            preview.set(CaptureRequest.CONTROL_AWB_LOCK, true)
            session.setRepeatingRequest(preview.build(), cb, handler)
            val t1 = System.nanoTime()
            while (System.nanoTime() - t1 < 2_000_000_000L) {
                val l = last
                if (l != null && l.get(CaptureResult.LENS_STATE) == CameraMetadata.LENS_STATE_STATIONARY &&
                    l.get(CaptureResult.CONTROL_AF_MODE) == CameraMetadata.CONTROL_AF_MODE_OFF) break
                Thread.sleep(30)
            }
            Thread.sleep(300)
            val held = last
            // 3. The burst: manual exposure copied from the locked result, so every frame matches.
            val exp = if (a.exposureNs > 0) a.exposureNs else held?.get(CaptureResult.SENSOR_EXPOSURE_TIME) ?: 33_000_000L
            val iso = if (a.iso > 0) a.iso else held?.get(CaptureResult.SENSOR_SENSITIVITY) ?: 100
            session.stopRepeating()
            Thread.sleep(150)
            yuvQ.clear(); rawQ.clear()
            collectingFlag.set(true)
            val stills = (0 until a.count).map {
                device.createCaptureRequest(CameraDevice.TEMPLATE_MANUAL).apply {
                    addTarget(yuvReader.surface)
                    rawReader?.let { r -> addTarget(r.surface) }
                    set(CaptureRequest.CONTROL_MODE, CameraMetadata.CONTROL_MODE_OFF)
                    set(CaptureRequest.CONTROL_AF_MODE, CameraMetadata.CONTROL_AF_MODE_OFF)
                    set(CaptureRequest.CONTROL_AE_MODE, CameraMetadata.CONTROL_AE_MODE_OFF)
                    set(CaptureRequest.LENS_FOCUS_DISTANCE, focus)
                    set(CaptureRequest.SENSOR_EXPOSURE_TIME, exp)
                    set(CaptureRequest.SENSOR_SENSITIVITY, iso)
                    set(CaptureRequest.SENSOR_FRAME_DURATION, maxOf(exp, 33_333_333L))
                    held?.get(CaptureResult.COLOR_CORRECTION_GAINS)?.let { g -> set(CaptureRequest.COLOR_CORRECTION_GAINS, g) }
                    held?.get(CaptureResult.COLOR_CORRECTION_TRANSFORM)?.let { t -> set(CaptureRequest.COLOR_CORRECTION_TRANSFORM, t) }
                    set(CaptureRequest.COLOR_CORRECTION_MODE, CameraMetadata.COLOR_CORRECTION_MODE_TRANSFORM_MATRIX)
                    set(CaptureRequest.EDGE_MODE, CameraMetadata.EDGE_MODE_OFF)
                    set(CaptureRequest.NOISE_REDUCTION_MODE, CameraMetadata.NOISE_REDUCTION_MODE_OFF)
                    set(CaptureRequest.LENS_OPTICAL_STABILIZATION_MODE,
                        if (a.ois) CameraMetadata.LENS_OPTICAL_STABILIZATION_MODE_ON else CameraMetadata.LENS_OPTICAL_STABILIZATION_MODE_OFF)
                    set(CaptureRequest.STATISTICS_LENS_SHADING_MAP_MODE, CameraMetadata.STATISTICS_LENS_SHADING_MAP_MODE_ON)
                    setTag("still")
                }.build()
            }
            session.captureBurst(stills, cb, handler)
            val meta = JSONArray()
            for (i in 0 until a.count) {
                val r = results.poll(5, TimeUnit.SECONDS) ?: error("no capture result $i")
                val y = yuvQ.poll(5, TimeUnit.SECONDS) ?: error("no YUV frame $i")
                writePgm(y, File(dir, "frame_%02d_luma.pgm".format(i)))
                y.close()
                rawQ.poll(5, TimeUnit.SECONDS)?.let { img ->
                    File(dir, "frame_%02d.dng".format(i)).outputStream().use { o ->
                        DngCreator(chars, r).use { it.writeImage(o, img) }
                    }
                    img.close()
                }
                meta.put(describe(r))
            }
            collectingFlag.set(false)
            val info = JSONObject()
                .put("schema", "microscope.bench_capture/1")
                .put("camera", a.cameraId)
                .put("yuv_size", JSONArray(listOf(yuvSize.width, yuvSize.height)))
                .put("raw_size", rawSize?.let { JSONArray(listOf(it.width, it.height)) })
                .put("active_array", JSONArray(listOf(active.left, active.top, active.right, active.bottom)))
                .put("requested_focus_diopters", a.focus.toDouble())
                .put("held_focus_diopters", focus.toDouble())
                .put("ois", a.ois)
                .put("frames", meta)
            File(dir, "frames.json").writeText(info.toString(1))
            session.close()
        } finally {
            device.close()
            yuvReader.close()
            rawReader?.close()
        }
    }

    private fun describe(r: TotalCaptureResult): JSONObject = JSONObject()
        .put("sensor_timestamp_ns", r.get(CaptureResult.SENSOR_TIMESTAMP))
        .put("exposure_ns", r.get(CaptureResult.SENSOR_EXPOSURE_TIME))
        .put("frame_duration_ns", r.get(CaptureResult.SENSOR_FRAME_DURATION))
        .put("iso", r.get(CaptureResult.SENSOR_SENSITIVITY))
        .put("focus_diopters", r.get(CaptureResult.LENS_FOCUS_DISTANCE)?.toDouble())
        .put("lens_state", r.get(CaptureResult.LENS_STATE))
        .put("af_mode", r.get(CaptureResult.CONTROL_AF_MODE))
        .put("ois_mode", r.get(CaptureResult.LENS_OPTICAL_STABILIZATION_MODE))
        .put("edge_mode", r.get(CaptureResult.EDGE_MODE))
        .put("nr_mode", r.get(CaptureResult.NOISE_REDUCTION_MODE))
        .put("black_level", r.get(CaptureResult.SENSOR_DYNAMIC_BLACK_LEVEL)?.let { JSONArray(it.map(Float::toDouble)) })
        .put("white_level", r.get(CaptureResult.SENSOR_DYNAMIC_WHITE_LEVEL))
        .put("wb_gains", r.get(CaptureResult.COLOR_CORRECTION_GAINS)?.let {
            JSONArray(listOf(it.red, it.greenEven, it.greenOdd, it.blue).map(Float::toDouble))
        })
        .put("noise_profile", r.get(CaptureResult.SENSOR_NOISE_PROFILE)?.let { np ->
            JSONArray(np.map { JSONArray(listOf(it.first, it.second)) })
        })
        .put("rolling_shutter_skew_ns", r.get(CaptureResult.SENSOR_ROLLING_SHUTTER_SKEW))

    private fun writePgm(img: Image, f: File) {
        val p = img.planes[0]
        val w = img.width
        val h = img.height
        val row = ByteArray(w)
        f.outputStream().buffered(1 shl 20).use { o ->
            o.write("P5\n$w $h\n255\n".toByteArray())
            val buf = p.buffer
            for (y in 0 until h) {
                buf.position(y * p.rowStride)
                if (p.pixelStride == 1) buf.get(row, 0, w) else for (x in 0 until w) row[x] = buf.get(y * p.rowStride + x * p.pixelStride)
                o.write(row)
            }
        }
    }

    @SuppressLint("MissingPermission")
    private fun openCamera(m: CameraManager, id: String): CameraDevice {
        val q = ArrayBlockingQueue<Any>(1)
        m.openCamera(id, object : CameraDevice.StateCallback() {
            override fun onOpened(d: CameraDevice) { q.offer(d) }
            override fun onDisconnected(d: CameraDevice) { d.close(); q.offer(IllegalStateException("disconnected")) }
            override fun onError(d: CameraDevice, e: Int) { d.close(); q.offer(IllegalStateException("camera error $e")) }
        }, handler)
        val r = q.poll(5, TimeUnit.SECONDS) ?: error("camera open timed out")
        if (r is Throwable) throw r
        return r as CameraDevice
    }

    @Suppress("DEPRECATION")
    private fun createSession(d: CameraDevice, surfaces: List<Surface>): CameraCaptureSession {
        val q = ArrayBlockingQueue<Any>(1)
        val latch = CountDownLatch(1)
        d.createCaptureSession(surfaces, object : CameraCaptureSession.StateCallback() {
            override fun onConfigured(s: CameraCaptureSession) { q.offer(s); latch.countDown() }
            override fun onConfigureFailed(s: CameraCaptureSession) { q.offer(IllegalStateException("session rejected")); latch.countDown() }
        }, handler)
        latch.await(5, TimeUnit.SECONDS)
        val r = q.poll() ?: error("session timed out")
        if (r is Throwable) throw r
        return r as CameraCaptureSession
    }

    companion object {
        private const val TAG = "BenchCapture"
    }
}
