import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:flutter_tts/flutter_tts.dart';

/// Offline Android/iOS TextToSpeech helper for reading Guardian alerts & screening
/// summaries aloud in English, Telugu (`te-IN`), Tamil (`ta-IN`), or Hindi (`hi-IN`).
class DeviceTtsHelper {
  DeviceTtsHelper();

  FlutterTts? _tts;
  bool _initialized = false;

  static String normalizeLocale(String? langOrLocale) {
    final s = (langOrLocale ?? 'en').trim().toLowerCase();
    if (s.startsWith('te')) return 'te-IN';
    if (s.startsWith('ta')) return 'ta-IN';
    if (s.startsWith('hi')) return 'hi-IN';
    return 'en-IN';
  }

  Future<void> _ensureInit() async {
    if (_initialized) return;
    _initialized = true;
    try {
      _tts = FlutterTts();
      await _tts?.awaitSpeakCompletion(true);
    } on MissingPluginException {
      _tts = null;
    } catch (_) {
      _tts = null;
    }
  }

  Future<void> speak(
    String text, {
    String langCode = 'en',
    VoidCallback? onComplete,
  }) async {
    final clean = text.trim();
    if (clean.isEmpty) {
      onComplete?.call();
      return;
    }
    await _ensureInit();
    final tts = _tts;
    if (tts == null) {
      onComplete?.call();
      return;
    }
    try {
      final locale = normalizeLocale(langCode);
      await tts.stop();
      await tts.setLanguage(locale);
      await tts.setSpeechRate(locale == 'en-IN' ? 0.48 : 0.44);
      await tts.setPitch(1.0);
      await tts.speak(clean);
    } on MissingPluginException {
      // Safe fallback under headless widget tests.
    } catch (_) {
      // Safe fallback if OS TTS engine unavailable.
    } finally {
      onComplete?.call();
    }
  }

  Future<void> stop() async {
    try {
      await _tts?.stop();
    } on MissingPluginException {
      // Ignore under widget test environment.
    } catch (_) {}
  }
}
