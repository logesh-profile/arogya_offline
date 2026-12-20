import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:flutter_tts/flutter_tts.dart';

/// Offline Android/iOS TextToSpeech helper for Telugu (`te-IN`), Tamil (`ta-IN`),
/// Hindi (`hi-IN`), and alert/helpline readout. Safely no-ops under headless tests.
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

  static String _sanitizeForSpeech(String text) {
    // Remove emoji symbols & extra spacing so Android TTS voices speak smoothly without stalling.
    final noEmoji = text.replaceAll(
      RegExp(r'[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}\u{FE0F}]', unicode: true),
      ' ',
    );
    return noEmoji.replaceAll(RegExp(r'\s+'), ' ').trim();
  }

  Future<void> speak(
    String text, {
    String langCode = 'en',
    VoidCallback? onComplete,
  }) async {
    final clean = _sanitizeForSpeech(text);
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
      await tts.setSpeechRate(locale == 'en-IN' ? 0.50 : 0.46);
      await tts.setPitch(1.0);
      await tts.speak(clean).timeout(const Duration(seconds: 15), onTimeout: () => 0);
    } on MissingPluginException {
      // Safe fallback in unit/widget test hosts without native channels.
    } catch (_) {
      // Non-fatal fallback if OS lacks a regional offline voice pack.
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
