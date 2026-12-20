import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:record/record.dart';
import 'package:web_socket_channel/web_socket_channel.dart';

import '../l10n/app_strings.dart';
import '../services/api_client.dart';
import '../services/device_tts_helper.dart';
import '../services/pcm_stream_player.dart';

class _LiveBubble {
  final String role;
  String text;
  final int? turnId;
  _LiveBubble({required this.role, required this.text, this.turnId});
}

class LiveVoiceScreen extends StatefulWidget {
  final UserApiClient api;
  final String sessionId;
  final String languagePref;

  const LiveVoiceScreen({
    super.key,
    required this.api,
    required this.sessionId,
    this.languagePref = 'auto',
  });

  @override
  State<LiveVoiceScreen> createState() => _LiveVoiceScreenState();
}

class _LiveVoiceScreenState extends State<LiveVoiceScreen> with SingleTickerProviderStateMixin {
  final AudioRecorder _recorder = AudioRecorder();
  final PcmStreamPlayer _pcmPlayer = PcmStreamPlayer();
  final DeviceTtsHelper _deviceTts = DeviceTtsHelper();
  final List<_LiveBubble> _bubbles = [];
  final List<Uint8List> _leadBuffer = [];
  final TextEditingController _inlineCtrl = TextEditingController();

  WebSocketChannel? _channel;
  StreamSubscription? _wsSub;
  StreamSubscription<Uint8List>? _micSub;
  late final AnimationController _orbAnim;

  bool _isMuted = false;
  bool _showTypeBar = false;
  bool _isPlayingAudio = false;
  bool _streamStarted = false;
  bool? _lastSentPlaying;
  int _minAcceptedTurnId = 0;
  int _activeTurnId = 0;
  int _activePcmGen = 0;
  int _leadBufferedBytes = 0;
  String _stateLabel = '';
  String _toneLabel = 'Natural';

  AppStrings get _s => AppStrings.of(widget.languagePref);

  static const int _leadBufferTargetBytes = 19200; // ~0.4s lead jitter buffer at 24kHz mono PCM16

  @override
  void initState() {
    super.initState();
    _stateLabel = _s.t('voice_connecting');
    _orbAnim = AnimationController(
      vsync: this,
      duration: const Duration(milliseconds: 1400),
    )..repeat(reverse: true);
    _startVoiceSession();
  }

  @override
  void dispose() {
    _stopAllPlayback();
    _deviceTts.stop();
    _micSub?.cancel();
    _wsSub?.cancel();
    _channel?.sink.close();
    _recorder.dispose();
    _inlineCtrl.dispose();
    _orbAnim.dispose();
    super.dispose();
  }

  Future<void> _startVoiceSession() async {
    try {
      final hasPerm = await _recorder.hasPermission();
      if (!hasPerm) {
        if (mounted) setState(() => _stateLabel = _s.t('mic_perm_needed'));
        return;
      }

      final wsUrl = widget.api.buildWsUrl('/api/ws/voice', {
        if (widget.api.token != null) 'token': widget.api.token!,
        'session_id': widget.sessionId,
      });

      if (mounted) setState(() => _stateLabel = _s.t('voice_connecting'));
      _channel = WebSocketChannel.connect(Uri.parse(wsUrl));
      _wsSub = _channel!.stream.listen(
        _onWsMessage,
        onError: (_) {
          _stopAllPlayback();
          if (mounted) setState(() => _stateLabel = _s.t('voice_interrupted'));
        },
        onDone: () {
          _stopAllPlayback();
          if (mounted) setState(() => _stateLabel = _s.t('voice_ended'));
        },
      );

      final user = widget.api.currentUser ?? const {};
      _sendJson({
        'type': 'config',
        if (widget.api.token != null) 'token': widget.api.token,
        'session_id': widget.sessionId,
        'voice_id': user['voice_id'] ?? 'en_female',
        'companion_name': user['companion_name'] ?? 'Arogya',
        'language_pref': widget.languagePref,
      });
      _sendPlaybackState(false);

      final pcmStream = await _recorder.startStream(
        const RecordConfig(
          encoder: AudioEncoder.pcm16bits,
          sampleRate: 16000,
          numChannels: 1,
        ),
      );
      _micSub = pcmStream.listen((bytes) {
        if (!_isMuted && _channel != null && bytes.isNotEmpty) {
          _channel!.sink.add(bytes);
        }
      });

      if (mounted) setState(() => _stateLabel = _s.t('voice_listening'));
    } catch (_) {
      if (mounted) setState(() => _stateLabel = _s.t('voice_start_err'));
    }
  }

  void _sendJson(Map<String, dynamic> payload) {
    try {
      _channel?.sink.add(jsonEncode(payload));
    } catch (_) {}
  }

  void _sendPlaybackState(bool playing) {
    if (_lastSentPlaying == playing) return;
    _lastSentPlaying = playing;
    _sendJson({'type': 'playback_state', 'playing': playing});
  }

  void _stopAllPlayback({int? rejectUpToTurn}) {
    if (rejectUpToTurn != null && rejectUpToTurn > _minAcceptedTurnId) {
      _minAcceptedTurnId = rejectUpToTurn;
    }
    _leadBuffer.clear();
    _leadBufferedBytes = 0;
    _streamStarted = false;
    _isPlayingAudio = false;
    _activePcmGen++;
    _pcmPlayer.stopNow();
    _sendPlaybackState(false);
  }

  Future<void> _ensurePcmStreamStartedAndFlush() async {
    if (_leadBuffer.isEmpty) return;
    final chunks = List<Uint8List>.from(_leadBuffer);
    _leadBuffer.clear();
    _leadBufferedBytes = 0;
    if (!_streamStarted) {
      _streamStarted = true;
      _isPlayingAudio = true;
      _sendPlaybackState(true);
      if (mounted) setState(() => _stateLabel = _s.t('voice_speaking'));
      _activePcmGen = await _pcmPlayer.startStream(
        onDone: () {
          _streamStarted = false;
          _isPlayingAudio = false;
          _sendPlaybackState(false);
          if (mounted && _stateLabel == _s.t('voice_speaking')) {
            setState(() => _stateLabel = _s.t('voice_listening'));
          }
        },
      );
    }
    for (final c in chunks) {
      await _pcmPlayer.feed(c, gen: _activePcmGen);
    }
  }

  void _onWsMessage(dynamic raw) {
    if (raw is! String) return;
    Map<String, dynamic> msg;
    try {
      msg = Map<String, dynamic>.from(jsonDecode(raw) as Map);
    } catch (_) {
      return;
    }

    final type = msg['type']?.toString();
    final turnId = msg['turn_id'] is int ? msg['turn_id'] as int : null;

    if (type == 'interrupted') {
      final reject = (turnId ?? _activeTurnId) + 1;
      _stopAllPlayback(rejectUpToTurn: reject);
      if (mounted) setState(() => _stateLabel = _s.t('voice_listening'));
      return;
    }

    if (type == 'error') {
      _stopAllPlayback(rejectUpToTurn: _activeTurnId + 1);
      if (mounted) setState(() => _stateLabel = _s.t('voice_listening'));
      return;
    }

    if (type == 'transcript' && msg['role'] == 'user') {
      if (turnId != null && turnId > _minAcceptedTurnId) {
        _minAcceptedTurnId = turnId;
      }
      _activeTurnId = turnId ?? _activeTurnId;
      _stopAllPlayback();
      if (mounted) {
        setState(() {
          _bubbles.add(_LiveBubble(role: 'user', text: msg['text']?.toString() ?? '', turnId: turnId));
        });
      }
      return;
    }

    if (type == 'telemetry') {
      final t = msg['tone_label']?.toString();
      if (t != null && t.isNotEmpty && mounted) {
        setState(() => _toneLabel = t);
      }
      return;
    }

    if (turnId != null && turnId < _minAcceptedTurnId) {
      return;
    }

    if (type == 'status') {
      final st = msg['state']?.toString();
      if (mounted) {
        if (st == 'processing') setState(() => _stateLabel = _s.t('voice_thinking'));
        else if (st == 'speaking') setState(() => _stateLabel = _s.t('voice_preparing'));
        else if (!_isPlayingAudio && !_streamStarted) setState(() => _stateLabel = _s.t('voice_listening'));
      }
      return;
    }

    if (type == 'transcript_chunk') {
      final chunkTxt = msg['text']?.toString() ?? '';
      if (chunkTxt.isEmpty) return;
      _upsertAssistantBubble(turnId, chunkTxt, append: true);
      return;
    }

    if (type == 'transcript_replace') {
      final fullTxt = msg['text']?.toString() ?? '';
      if (fullTxt.isEmpty) return;
      _upsertAssistantBubble(turnId, fullTxt, append: false);
      return;
    }

    if (type == 'audio_chunk' && msg['pcm16_b64'] != null) {
      final pcm = base64Decode(msg['pcm16_b64'] as String);
      if (pcm.isEmpty) return;
      if (_streamStarted) {
        _pcmPlayer.feed(pcm, gen: _activePcmGen);
      } else {
        _leadBuffer.add(pcm);
        _leadBufferedBytes += pcm.length;
        if (_leadBufferedBytes >= _leadBufferTargetBytes) {
          _ensurePcmStreamStartedAndFlush();
        }
      }
      return;
    }

    if (type == 'turn_complete') {
      final full = msg['full_text']?.toString() ?? '';
      final respLang = msg['language']?.toString();
      final ttsMode = msg['tts_mode']?.toString() ?? 'svara';
      final ttsLang = (msg['tts_lang'] ?? respLang ?? 'en').toString();
      final useDeviceTts = ttsMode == 'device' || (respLang != null && respLang != 'en');
      if (full.isNotEmpty) {
        _upsertAssistantBubble(turnId, full, append: false);
      }
      if (useDeviceTts && full.isNotEmpty) {
        _sendPlaybackState(true);
        if (mounted) {
          setState(() => _stateLabel = AppStrings.of(widget.languagePref, detectedLang: respLang).t('voice_speaking'));
        }
        _deviceTts.speak(
          full,
          langCode: ttsLang,
          onComplete: () {
            _sendPlaybackState(false);
            if (mounted) {
              setState(() => _stateLabel = AppStrings.of(widget.languagePref, detectedLang: respLang).t('voice_listening'));
            }
          },
        );
      } else if (_leadBuffer.isNotEmpty) {
        _ensurePcmStreamStartedAndFlush().then((_) {
          if (_streamStarted) {
            _pcmPlayer.finishStream(gen: _activePcmGen);
          }
        });
      } else if (_streamStarted) {
        _pcmPlayer.finishStream(gen: _activePcmGen);
      } else {
        _sendPlaybackState(false);
        if (mounted) {
          setState(() => _stateLabel = AppStrings.of(widget.languagePref, detectedLang: respLang).t('voice_listening'));
        }
      }
      if (mounted && msg['is_crisis'] == true) {
        _showCrisisDialog();
      }
    }
  }

  void _upsertAssistantBubble(int? turnId, String text, {required bool append}) {
    if (!mounted) return;
    setState(() {
      final idx = _bubbles.lastIndexWhere((b) => b.role == 'ai' && b.turnId == turnId);
      if (idx >= 0) {
        _bubbles[idx].text = append ? '${_bubbles[idx].text} $text'.trim() : text;
      } else {
        _bubbles.add(_LiveBubble(role: 'ai', text: text, turnId: turnId));
      }
    });
  }

  void _interruptNow() {
    _stopAllPlayback(rejectUpToTurn: _activeTurnId + 1);
    _deviceTts.stop();
    _sendJson({'type': 'interrupt'});
    setState(() => _stateLabel = AppStrings.of(widget.languagePref).t('voice_listening'));
  }

  void _sendInlineText() {
    final txt = _inlineCtrl.text.trim();
    if (txt.isEmpty) return;
    _inlineCtrl.clear();
    _interruptNow();
    setState(() {
      _bubbles.add(_LiveBubble(role: 'user', text: txt));
    });
    _sendJson({'type': 'text_turn', 'text': txt, 'language': widget.languagePref});
  }

  void _showCrisisDialog() {
    final s = _s;
    showDialog<void>(
      context: context,
      builder: (_) => AlertDialog(
        title: Text(s.t('crisis_title')),
        content: Text(s.t('crisis_body')),
        actions: [TextButton(onPressed: () => Navigator.pop(context), child: Text(s.t('ok_close')))],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final s = _s;
    return Scaffold(
      backgroundColor: const Color(0xFF09090B),
      appBar: AppBar(
        backgroundColor: Colors.transparent,
        title: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(s.t('live_voice_title'), style: const TextStyle(fontSize: 17, fontWeight: FontWeight.w600)),
            Text('$_toneLabel', style: const TextStyle(fontSize: 11, color: Colors.white60)),
          ],
        ),
        actions: [
          IconButton(
            tooltip: s.t('ok_close'),
            icon: const Icon(Icons.close),
            onPressed: () => Navigator.pop(context),
          ),
        ],
      ),
      body: SafeArea(
        child: Column(
          children: [
            Expanded(
              child: ListView.builder(
                padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
                itemCount: _bubbles.length,
                itemBuilder: (_, i) {
                  final b = _bubbles[i];
                  final isUser = b.role == 'user';
                  return Align(
                    alignment: isUser ? Alignment.centerRight : Alignment.centerLeft,
                    child: Container(
                      margin: const EdgeInsets.symmetric(vertical: 5),
                      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                      constraints: const BoxConstraints(maxWidth: 300),
                      decoration: BoxDecoration(
                        color: isUser ? Colors.white : const Color(0xFF18181B),
                        borderRadius: BorderRadius.circular(16),
                        border: isUser ? null : Border.all(color: Colors.white12),
                      ),
                      child: Text(
                        b.text,
                        style: TextStyle(color: isUser ? Colors.black : Colors.white, fontSize: 14.5),
                      ),
                    ),
                  );
                },
              ),
            ),
            const SizedBox(height: 8),
            Semantics(
              label: s.t('interrupt_hint'),
              button: true,
              child: GestureDetector(
                onTap: _interruptNow,
                child: AnimatedBuilder(
                  animation: _orbAnim,
                  builder: (_, __) {
                    final scale = _isPlayingAudio ? (1.0 + _orbAnim.value * 0.14) : (1.0 + _orbAnim.value * 0.05);
                    return Transform.scale(
                      scale: scale,
                      child: Container(
                        width: 112,
                        height: 112,
                        decoration: BoxDecoration(
                          shape: BoxShape.circle,
                          gradient: RadialGradient(
                            colors: _isPlayingAudio
                                ? [Colors.tealAccent.shade200, Colors.blueGrey.shade900]
                                : [Colors.white70, Colors.black87],
                          ),
                          boxShadow: [
                            BoxShadow(
                              color: _isPlayingAudio ? Colors.tealAccent.withValues(alpha: 0.35) : Colors.white12,
                              blurRadius: 28,
                              spreadRadius: 4,
                            ),
                          ],
                        ),
                        child: Icon(
                          _isMuted ? Icons.mic_off_rounded : Icons.graphic_eq_rounded,
                          color: Colors.white,
                          size: 38,
                        ),
                      ),
                    );
                  },
                ),
              ),
            ),
            const SizedBox(height: 10),
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 6),
              decoration: BoxDecoration(
                color: Colors.white10,
                borderRadius: BorderRadius.circular(999),
              ),
              child: Text(_stateLabel, style: const TextStyle(fontSize: 12.5, color: Colors.white70)),
            ),
            if (_showTypeBar)
              Padding(
                padding: const EdgeInsets.fromLTRB(16, 10, 16, 0),
                child: Row(
                  children: [
                    Expanded(
                      child: TextField(
                        controller: _inlineCtrl,
                        onSubmitted: (_) => _sendInlineText(),
                        decoration: InputDecoration(
                          isDense: true,
                          hintText: s.t('type_in_call'),
                          border: const OutlineInputBorder(),
                        ),
                      ),
                    ),
                    const SizedBox(width: 8),
                    IconButton.filled(
                      tooltip: s.t('send_msg'),
                      onPressed: _sendInlineText,
                      icon: const Icon(Icons.arrow_forward),
                    ),
                  ],
                ),
              ),
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 16, horizontal: 24),
              child: Row(
                mainAxisAlignment: MainAxisAlignment.spaceEvenly,
                children: [
                  OutlinedButton(
                    style: OutlinedButton.styleFrom(minimumSize: const Size(64, 48)),
                    onPressed: () => setState(() => _showTypeBar = !_showTypeBar),
                    child: Text(s.t('add_type_btn')),
                  ),
                  Semantics(
                    label: _isMuted ? s.t('voice_muted') : s.t('voice_listening'),
                    button: true,
                    excludeSemantics: true,
                    child: FilledButton.tonal(
                      style: FilledButton.styleFrom(minimumSize: const Size(64, 48)),
                      onPressed: () {
                        setState(() {
                          _isMuted = !_isMuted;
                          _stateLabel = _isMuted ? s.t('voice_muted') : s.t('voice_listening');
                        });
                      },
                      child: Icon(_isMuted ? Icons.mic_off : Icons.mic),
                    ),
                  ),
                  Semantics(
                    label: s.t('end_call'),
                    button: true,
                    excludeSemantics: true,
                    child: FilledButton(
                      style: FilledButton.styleFrom(
                        backgroundColor: Colors.redAccent,
                        minimumSize: const Size(64, 48),
                      ),
                      onPressed: () => Navigator.pop(context),
                      child: const Icon(Icons.call_end),
                    ),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}
