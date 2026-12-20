package com.arogya.arogya_guardian_app

import android.content.Intent
import android.net.Uri
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel

class MainActivity : FlutterActivity() {
    companion object {
        private const val HELPLINE_CHANNEL = "com.arogya.guardian/helpline"
    }

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, HELPLINE_CHANNEL)
            .setMethodCallHandler { call, result ->
                if (call.method == "dialNumber") {
                    val rawNumber = call.argument<String>("number") ?: "14416"
                    val clean = rawNumber.replace(Regex("[^0-9+]"), "")
                    val numberToDial = if (clean.isEmpty()) "14416" else clean
                    try {
                        val dialIntent = Intent(Intent.ACTION_DIAL).apply {
                            data = Uri.parse("tel:$numberToDial")
                            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                        }
                        startActivity(dialIntent)
                        result.success(true)
                    } catch (e: Exception) {
                        result.error("DIAL_FAILED", e.message ?: "Could not open Phone dialer", null)
                    }
                } else {
                    result.notImplemented()
                }
            }
    }
}
