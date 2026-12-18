import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:audioplayers/audioplayers.dart';
import 'package:flutter/material.dart';
import 'package:record/record.dart';
import 'package:web_socket_channel/web_socket_channel.dart';

import '../services/api_client.dart';
import '../services/audio_utils.dart';

class _LiveBubble {
  final String role;
  String text;
  final int? turnId;
  _LiveBubble({required this.role, required this.text, this.turnId});
}

class LiveVoiceScreen extends StatefulWidget {
  final UserApiClient api;
  final String sessionId;

  const LiveVoiceScreen({
    super.key,
    required this.api,
    required this.sessionId,
  });

  @override
  State<LiveVoiceScreen> createState() => _LiveVoiceScreenState();
}

class _LiveVoiceScreenState extends State<LiveVoiceScreen> with SingleTickerProviderStateMixin {
  final AudioRecorder _recorder = AudioRecorder();
  final AudioPlayer _player = AudioPlayer();
  final List<_LiveBubble> _bubbles = [];
  final List<Uint8List> _pendingPcmChunks = [];
  final TextEditingController _inlineCtrl = TextEditingController();

  WebSocketChannel? _channel;
  StreamSubscription? _wsSub;
  StreamSubscription<Uint8List>? _micSub;
  StreamSubscription<void>? _playerCompleteSub;
  late final AnimationController _orbAnim;

  bool _isMuted = false;
  bool _showTypeBar = false;
  bool _isPlayingAudio = false;
  bool _turnEndedPushingAudio = false;
  bool? _lastSentPlaying;
  int _minAcceptedTurnId = 0;
  int _activeTurnId = 0;
  int _bufferedAudioBytes = 0;
  String _stateLabel = 'Starting microphone...';
  String _toneLabel = 'Natural';

  final List<Uint8List> _wavQueue = [];
  bool _drainingPlayer = false;

  @override
  void initState() {
    super.initState();
    _orbAnim = AnimationController(
      vsync: this,
      duration: const Duration(milliseconds: 1400),
    )..repeat(reverse: true);
    _playerCompleteSub = _player.onPlayerComplete.listen((_) {
      _isPlayingAudio = false;
      _playNextWavInQueue();
    });
    _startVoiceSession();
  }

  @override
  void dispose() {
    _stopAllPlayback();
    _micSub?.cancel();
    _wsSub?.cancel();
    _playerCompleteSub?.cancel();
    _channel?.sink.close();
    _recorder.dispose();
    _player.dispose();
    _inlineCtrl.dispose();
    _orbAnim.dispose();
    super.dispose();
  }

  Future<void> _startVoiceSession() async {
    try {
      final hasPerm = await _recorder.hasPermission();
      if (!hasPerm) {
        if (mounted) setState(() => _stateLabel = 'Please grant microphone access');
        return;
      }

      final wsUrl = widget.api.buildWsUrl('/api/ws/voice', {
        if (widget.api.token != null) 'token': widget.api.token!,
        'session_id': widget.sessionId,
      });

      if (mounted) setState(() => _stateLabel = 'Connecting voice...');
      _channel = WebSocketChannel.connect(Uri.parse(wsUrl));
      _wsSub = _channel!.stream.listen(
        _onWsMessage,
        onError: (_) {
          _stopAllPlayback();
          if (mounted) setState(() => _stateLabel = 'Voice connection interrupted');
        },
        onDone: () {
          _stopAllPlayback();
          if (mounted) setState(() => _stateLabel = 'Voice session ended');
        },
      );

      final user = widget.api.currentUser ?? const {};
      _sendJson({
        'type': 'config',
        if (widget.api.token != null) 'token': widget.api.token,
        'session_id': widget.sessionId,
        'voice_id': user['voice_id'] ?? 'en_female',
        'companion_name': user['companion_name'] ?? 'Arogya',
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

      if (mounted) setState(() => _stateLabel = 'Listening to you...');
    } catch (_) {
      if (mounted) setState(() => _stateLabel = 'Could not start voice session');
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
    _pendingPcmChunks.clear();
    _bufferedAudioBytes = 0;
    _wavQueue.clear();
    _turnEndedPushingAudio = false;
    _isPlayingAudio = false;
    _player.stop().catchError((_) {});
    _sendPlaybackState(false);
  }

  void _flushPendingPcmToWavQueue() {
    if (_pendingPcmChunks.isEmpty) return;
    final total = _pendingPcmChunks.fold<int>(0, (acc, b) => acc + b.length);
    final merged = Uint8List(total);
    var offset = 0;
    for (final c in _pendingPcmChunks) {
      merged.setRange(offset, offset + c.length, c);
      offset += c.length;
    }
    _pendingPcmChunks.clear();
    _bufferedAudioBytes = 0;
    _wavQueue.add(wrapPcm16AsWav(merged, sampleRate: 24000));
    _playNextWavInQueue();
  }

  Future<void> _playNextWavInQueue() async {
    if (_drainingPlayer || _isPlayingAudio) return;
    if (_wavQueue.isEmpty) {
      if (!_turnEndedPushingAudio) {
        _sendPlaybackState(false);
        if (mounted && _stateLabel.startsWith('Speaking')) {
          setState(() => _stateLabel = 'Listening to you...');
        }
      }
      return;
    }

    _drainingPlayer = true;
    try {
      final wav = _wavQueue.removeAt(0);
      _isPlayingAudio = true;
      _sendPlaybackState(true);
      if (mounted) setState(() => _stateLabel = 'Speaking... (tap orb to interrupt)');
      await _player.play(BytesSource(wav));
    } catch (_) {
      _isPlayingAudio = false;
    } finally {
      _drainingPlayer = false;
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
      if (mounted) setState(() => _stateLabel = 'Listening to you...');
      return;
    }

    if (type == 'error') {
      _stopAllPlayback(rejectUpToTurn: _activeTurnId + 1);
      if (mounted) setState(() => _stateLabel = 'Listening to you...');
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
        if (st == 'processing') setState(() => _stateLabel = 'Thinking...');
        else if (st == 'speaking') setState(() => _stateLabel = 'Preparing voice...');
        else if (!_isPlayingAudio && _wavQueue.isEmpty) setState(() => _stateLabel = 'Listening to you...');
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
      _turnEndedPushingAudio = true;
      final pcm = base64Decode(msg['pcm16_b64'] as String);
      _pendingPcmChunks.add(pcm);
      _bufferedAudioBytes += pcm.length;
      // Accumulate ~1.8s of 24kHz mono PCM16 (~86,400 bytes) per playable WAV block for smooth streaming
      if (_bufferedAudioBytes >= 86400) {
        _flushPendingPcmToWavQueue();
      }
      return;
    }

    if (type == 'turn_complete') {
      _turnEndedPushingAudio = false;
      final full = msg['full_text']?.toString() ?? '';
      if (full.isNotEmpty) {
        _upsertAssistantBubble(turnId, full, append: false);
      }
      _flushPendingPcmToWavQueue();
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
    _sendJson({'type': 'interrupt'});
    setState(() => _stateLabel = 'Listening to you...');
  }

  void _sendInlineText() {
    final txt = _inlineCtrl.text.trim();
    if (txt.isEmpty) return;
    _inlineCtrl.clear();
    _interruptNow();
    setState(() {
      _bubbles.add(_LiveBubble(role: 'user', text: txt));
    });
    _sendJson({'type': 'text_turn', 'text': txt});
  }

  void _showCrisisDialog() {
    showDialog<void>(
      context: context,
      builder: (_) => AlertDialog(
        title: const Text('24/7 Confidential Support'),
        content: const Text('Tele MANAS: 14416\nKIRAN Helpline: 1800-599-0019\nEmergency: 112'),
        actions: [TextButton(onPressed: () => Navigator.pop(context), child: const Text('Close'))],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: const Color(0xFF09090B),
      appBar: AppBar(
        backgroundColor: Colors.transparent,
        title: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text('Live Voice', style: TextStyle(fontSize: 17, fontWeight: FontWeight.w600)),
            Text('Tone: $_toneLabel', style: const TextStyle(fontSize: 11, color: Colors.white60)),
          ],
        ),
        actions: [
          IconButton(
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
            GestureDetector(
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
                        decoration: const InputDecoration(
                          isDense: true,
                          hintText: 'Type while in call...',
                          border: OutlineInputBorder(),
                        ),
                      ),
                    ),
                    const SizedBox(width: 8),
                    IconButton.filled(onPressed: _sendInlineText, icon: const Icon(Icons.arrow_forward)),
                  ],
                ),
              ),
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 16, horizontal: 24),
              child: Row(
                mainAxisAlignment: MainAxisAlignment.spaceEvenly,
                children: [
                  OutlinedButton(
                    onPressed: () => setState(() => _showTypeBar = !_showTypeBar),
                    child: const Text('+ Type'),
                  ),
                  FilledButton.tonal(
                    onPressed: () {
                      setState(() {
                        _isMuted = !_isMuted;
                        _stateLabel = _isMuted ? 'Microphone muted' : 'Listening to you...';
                      });
                    },
                    child: Icon(_isMuted ? Icons.mic_off : Icons.mic),
                  ),
                  FilledButton(
                    style: FilledButton.styleFrom(backgroundColor: Colors.redAccent),
                    onPressed: () => Navigator.pop(context),
                    child: const Icon(Icons.call_end),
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
