import 'dart:async';
import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';

/// Low-latency 24 kHz mono PCM16 streaming player backed by Android AudioTrack.
class PcmStreamPlayer {
  static const MethodChannel _channel = MethodChannel('com.arogya/pcm_player');

  int _activeGen = 0;
  VoidCallback? _onDone;
  bool _handlerAttached = false;

  void _ensureHandler() {
    if (_handlerAttached) return;
    _handlerAttached = true;
    _channel.setMethodCallHandler((call) async {
      if (call.method == 'onPlaybackDone') {
        final gen = call.arguments is int ? call.arguments as int : -1;
        if (gen == _activeGen && _onDone != null) {
          final cb = _onDone;
          _onDone = null;
          cb?.call();
        }
      }
    });
  }

  Future<int> startStream({VoidCallback? onDone}) async {
    _ensureHandler();
    _onDone = onDone;
    try {
      final res = await _channel.invokeMethod<int>('start');
      _activeGen = res ?? (_activeGen + 1);
    } on MissingPluginException {
      _activeGen++;
    } on PlatformException {
      _activeGen++;
    }
    return _activeGen;
  }

  Future<void> feed(Uint8List pcmBytes, {int? gen}) async {
    if (pcmBytes.isEmpty) return;
    final targetGen = gen ?? _activeGen;
    if (targetGen != _activeGen) return;
    try {
      await _channel.invokeMethod<void>('write', {
        'bytes': pcmBytes,
        'gen': targetGen,
      });
    } on MissingPluginException {
      // Headless unit test environment
    } on PlatformException {
      // Ignore disposed channel
    }
  }

  Future<void> finishStream({int? gen}) async {
    final targetGen = gen ?? _activeGen;
    if (targetGen != _activeGen) return;
    try {
      await _channel.invokeMethod<void>('finish', {'gen': targetGen});
    } on MissingPluginException {
      _onDone?.call();
      _onDone = null;
    } on PlatformException {
      _onDone?.call();
      _onDone = null;
    }
  }

  Future<void> stopNow() async {
    _activeGen++;
    _onDone = null;
    try {
      await _channel.invokeMethod<void>('stop');
    } on MissingPluginException {
      // Ignore in widget tests
    } on PlatformException {
      // Ignore
    }
  }
}
