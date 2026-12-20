package com.arogya.arogya_user_app

import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioManager
import android.media.AudioTrack
import android.os.Handler
import android.os.Looper
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicInteger

class MainActivity : FlutterActivity() {
    private val channelName = "com.arogya/pcm_player"
    private val sampleRate = 24000
    private val executor: ExecutorService = Executors.newSingleThreadExecutor()
    private val generation = AtomicInteger(0)
    private val mainHandler = Handler(Looper.getMainLooper())
    private val trackLock = Any()

    @Volatile
    private var audioTrack: AudioTrack? = null
    @Volatile
    private var writtenFrames: Long = 0L
    private lateinit var methodChannel: MethodChannel

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        methodChannel = MethodChannel(flutterEngine.dartExecutor.binaryMessenger, channelName)
        methodChannel.setMethodCallHandler { call, result ->
            when (call.method) {
                "start" -> {
                    val turnGen = startTrack()
                    result.success(turnGen)
                }
                "write" -> {
                    val bytes = call.argument<ByteArray>("bytes")
                    val turnGen = call.argument<Int>("gen") ?: generation.get()
                    if (bytes != null && bytes.isNotEmpty()) {
                        executor.execute {
                            writePcmInternal(bytes, turnGen)
                        }
                    }
                    result.success(null)
                }
                "finish" -> {
                    val turnGen = call.argument<Int>("gen") ?: generation.get()
                    executor.execute {
                        finishTrackInternal(turnGen)
                    }
                    result.success(null)
                }
                "stop" -> {
                    stopTrackImmediately()
                    result.success(null)
                }
                else -> result.notImplemented()
            }
        }
    }

    private fun startTrack(): Int {
        val nextGen = generation.incrementAndGet()
        synchronized(trackLock) {
            releaseTrackLocked()
            val minBuf = AudioTrack.getMinBufferSize(
                sampleRate,
                AudioFormat.CHANNEL_OUT_MONO,
                AudioFormat.ENCODING_PCM_16BIT,
            )
            val bufferBytes = maxOf(minBuf * 4, sampleRate * 2)
            val track = AudioTrack(
                AudioAttributes.Builder()
                    .setUsage(AudioAttributes.USAGE_MEDIA)
                    .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                    .build(),
                AudioFormat.Builder()
                    .setSampleRate(sampleRate)
                    .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                    .setChannelMask(AudioFormat.CHANNEL_OUT_MONO)
                    .build(),
                bufferBytes,
                AudioTrack.MODE_STREAM,
                AudioManager.AUDIO_SESSION_ID_GENERATE,
            )
            writtenFrames = 0L
            track.play()
            audioTrack = track
        }
        return nextGen
    }

    private fun writePcmInternal(bytes: ByteArray, turnGen: Int) {
        if (generation.get() != turnGen) return
        val track = synchronized(trackLock) { audioTrack } ?: return
        var offset = 0
        while (offset < bytes.size && generation.get() == turnGen) {
            val wrote = try {
                track.write(bytes, offset, bytes.size - offset, AudioTrack.WRITE_BLOCKING)
            } catch (_: Throwable) {
                -1
            }
            if (wrote <= 0) break
            offset += wrote
            writtenFrames += (wrote / 2).toLong()
        }
    }

    private fun finishTrackInternal(turnGen: Int) {
        if (generation.get() != turnGen) return
        val track = synchronized(trackLock) { audioTrack } ?: run {
            notifyDone(turnGen)
            return
        }
        try {
            track.stop()
        } catch (_: Throwable) {}

        val deadline = System.currentTimeMillis() + 2500L
        while (generation.get() == turnGen && System.currentTimeMillis() < deadline) {
            val head = try {
                track.playbackHeadPosition.toLong() and 0xFFFFFFFFL
            } catch (_: Throwable) {
                writtenFrames
            }
            if (head >= writtenFrames) break
            try {
                Thread.sleep(35L)
            } catch (_: InterruptedException) {
                break
            }
        }
        if (generation.get() == turnGen) {
            synchronized(trackLock) {
                if (generation.get() == turnGen) {
                    releaseTrackLocked()
                }
            }
            notifyDone(turnGen)
        }
    }

    private fun stopTrackImmediately() {
        generation.incrementAndGet()
        synchronized(trackLock) {
            val t = audioTrack
            audioTrack = null
            if (t != null) {
                try {
                    t.pause()
                } catch (_: Throwable) {}
                try {
                    t.flush()
                } catch (_: Throwable) {}
                try {
                    t.release()
                } catch (_: Throwable) {}
            }
            writtenFrames = 0L
        }
    }

    private fun releaseTrackLocked() {
        val prev = audioTrack
        audioTrack = null
        if (prev != null) {
            try {
                prev.pause()
            } catch (_: Throwable) {}
            try {
                prev.flush()
            } catch (_: Throwable) {}
            try {
                prev.release()
            } catch (_: Throwable) {}
        }
        writtenFrames = 0L
    }

    private fun notifyDone(turnGen: Int) {
        mainHandler.post {
            try {
                methodChannel.invokeMethod("onPlaybackDone", turnGen)
            } catch (_: Throwable) {}
        }
    }

    override fun onDestroy() {
        stopTrackImmediately()
        executor.shutdownNow()
        super.onDestroy()
    }
}
