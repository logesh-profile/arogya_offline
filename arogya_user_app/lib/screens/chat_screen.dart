import 'dart:async';
import 'dart:typed_data';

import 'package:audioplayers/audioplayers.dart';
import 'package:flutter/material.dart';

import '../services/api_client.dart';
import 'live_voice_screen.dart';

class _ChatMsg {
  final String role;
  String text;
  _ChatMsg({required this.role, required this.text});
}

class ChatScreen extends StatefulWidget {
  final UserApiClient api;
  final VoidCallback onSignedOut;

  const ChatScreen({
    super.key,
    required this.api,
    required this.onSignedOut,
  });

  @override
  State<ChatScreen> createState() => _ChatScreenState();
}

class _ChatScreenState extends State<ChatScreen> {
  final TextEditingController _msgCtrl = TextEditingController();
  final ScrollController _scrollCtrl = ScrollController();
  final AudioPlayer _speakerPlayer = AudioPlayer();

  List<Map<String, dynamic>> _sessions = [];
  String? _currentSessionId;
  String _currentSessionTitle = 'New Conversation';
  final List<_ChatMsg> _messages = [];
  bool _sending = false;
  bool _speakerOn = true;

  @override
  void initState() {
    super.initState();
    _loadSessions();
  }

  @override
  void dispose() {
    _msgCtrl.dispose();
    _scrollCtrl.dispose();
    _speakerPlayer.dispose();
    super.dispose();
  }

  String get _companionName => (widget.api.currentUser?['companion_name'] ?? 'Arogya').toString();
  String get _displayName => (widget.api.currentUser?['display_name'] ?? 'Friend').toString();

  Future<void> _loadSessions() async {
    try {
      final list = await widget.api.fetchSessions();
      if (!mounted) return;
      setState(() => _sessions = list);
      if (_currentSessionId == null && list.isNotEmpty) {
        await _selectSession(list.first['session_id'].toString(), list.first['title']?.toString() ?? 'Conversation');
      }
    } catch (_) {}
  }

  Future<void> _selectSession(String sessionId, String title) async {
    try {
      final msgs = await widget.api.fetchMessages(sessionId);
      if (!mounted) return;
      setState(() {
        _currentSessionId = sessionId;
        _currentSessionTitle = title;
        _messages
          ..clear()
          ..addAll(msgs.map((m) => _ChatMsg(role: m['role']?.toString() ?? 'ai', text: m['text']?.toString() ?? '')));
      });
      _scrollBottom();
    } catch (_) {}
  }

  Future<void> _createNewSession() async {
    try {
      final s = await widget.api.createSession();
      if (!mounted) return;
      setState(() {
        _currentSessionId = s['session_id'].toString();
        _currentSessionTitle = s['title']?.toString() ?? 'New Conversation';
        _messages.clear();
      });
      await _loadSessions();
    } catch (_) {}
  }

  void _scrollBottom() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (_scrollCtrl.hasClients) {
        _scrollCtrl.animateTo(
          _scrollCtrl.position.maxScrollExtent,
          duration: const Duration(milliseconds: 200),
          curve: Curves.easeOut,
        );
      }
    });
  }

  Future<void> _sendText([String? preset]) async {
    final text = (preset ?? _msgCtrl.text).trim();
    if (text.isEmpty || _sending) return;
    if (preset == null) _msgCtrl.clear();

    setState(() {
      _sending = true;
      _messages.add(_ChatMsg(role: 'user', text: text));
      _messages.add(_ChatMsg(role: 'ai', text: 'Reflecting...'));
    });
    _scrollBottom();

    try {
      if (_currentSessionId == null) {
        final s = await widget.api.createSession();
        _currentSessionId = s['session_id'].toString();
      }
      final res = await widget.api.sendTextMessage(sessionId: _currentSessionId!, text: text);
      final reply = res['reply_text']?.toString() ?? "I'm right here with you.";
      final newTitle = res['conversation_title']?.toString();

      if (mounted) {
        setState(() {
          if (_messages.isNotEmpty) _messages.last.text = reply;
          if (newTitle != null && newTitle.isNotEmpty && _currentSessionTitle == 'New Conversation') {
            _currentSessionTitle = newTitle;
          }
        });
      }
      _scrollBottom();

      if (res['is_crisis'] == true && mounted) {
        _showHelplines();
      } else if (_speakerOn && reply.isNotEmpty) {
        _playTtsReply(reply);
      }
      await _loadSessions();
    } catch (e) {
      if (mounted && _messages.isNotEmpty) {
        setState(() => _messages.last.text = 'Could not reach your home server right now.');
      }
    } finally {
      if (mounted) setState(() => _sending = false);
    }
  }

  Future<void> _playTtsReply(String text) async {
    try {
      final voiceId = (widget.api.currentUser?['voice_id'] ?? 'en_female').toString();
      final bytes = await widget.api.synthesizeWav(text, voiceId: voiceId);
      if (bytes != null && bytes.isNotEmpty && mounted && _speakerOn) {
        await _speakerPlayer.stop();
        await _speakerPlayer.play(BytesSource(Uint8List.fromList(bytes)));
      }
    } catch (_) {}
  }

  Future<void> _openLiveVoice() async {
    if (_currentSessionId == null) {
      await _createNewSession();
    }
    if (!mounted || _currentSessionId == null) return;
    await _speakerPlayer.stop();
    await Navigator.of(context).push(
      MaterialPageRoute(
        builder: (_) => LiveVoiceScreen(api: widget.api, sessionId: _currentSessionId!),
      ),
    );
    await _selectSession(_currentSessionId!, _currentSessionTitle);
    await _loadSessions();
  }

  Future<void> _openQuickCheckin() async {
    int mood = 3;
    int stress = 2;
    final noteCtrl = TextEditingController();
    await showDialog<void>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (_, setSt) => AlertDialog(
          title: const Text('Quick Mood Check-In'),
          content: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text('1. Overall mood today (1 low – 5 great)', style: TextStyle(fontSize: 13)),
                const SizedBox(height: 6),
                Row(
                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                  children: List.generate(5, (i) {
                    final v = i + 1;
                    return ChoiceChip(
                      label: Text('$v'),
                      selected: mood == v,
                      onSelected: (_) => setSt(() => mood = v),
                    );
                  }),
                ),
                const SizedBox(height: 14),
                const Text('2. Stress or tension level (1 calm – 5 high)', style: TextStyle(fontSize: 13)),
                const SizedBox(height: 6),
                Row(
                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                  children: List.generate(5, (i) {
                    final v = i + 1;
                    return ChoiceChip(
                      label: Text('$v'),
                      selected: stress == v,
                      onSelected: (_) => setSt(() => stress = v),
                    );
                  }),
                ),
                const SizedBox(height: 12),
                TextField(
                  controller: noteCtrl,
                  decoration: const InputDecoration(hintText: 'Optional note...', border: OutlineInputBorder()),
                ),
              ],
            ),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Cancel')),
            FilledButton(
              onPressed: () async {
                try {
                  await widget.api.submitCheckin(
                    moodScore: mood,
                    stressScore: stress,
                    note: noteCtrl.text.trim(),
                  );
                  if (ctx.mounted) Navigator.pop(ctx);
                  if (mounted) {
                    ScaffoldMessenger.of(context).showSnackBar(
                      const SnackBar(content: Text('Check-in saved quietly.')),
                    );
                  }
                } catch (e) {
                  if (mounted) {
                    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(e.toString())));
                  }
                }
              },
              child: const Text('Save'),
            ),
          ],
        ),
      ),
    );
    noteCtrl.dispose();
  }

  Future<void> _openGroundingBreath() async {
    var mode = 'box';
    var running = false;
    var phaseText = 'Tap Start';
    var cyclesDone = 0;
    Timer? timer;

    await showDialog<void>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (_, setSt) {
          void toggle() {
            if (running) {
              timer?.cancel();
              setSt(() {
                running = false;
                phaseText = 'Paused';
              });
              return;
            }
            running = true;
            var tick = 0;
            final seq = mode == 'box'
                ? const [('Inhale...', 4), ('Hold gently...', 4), ('Exhale slowly...', 4), ('Rest...', 4)]
                : const [('Inhale...', 4), ('Hold breath...', 7), ('Long exhale...', 8)];
            var stepIdx = 0;
            var stepLeft = seq[0].$2;
            setSt(() => phaseText = '${seq[0].$1} ($stepLeft)');
            timer = Timer.periodic(const Duration(seconds: 1), (_) {
              tick++;
              stepLeft--;
              if (stepLeft <= 0) {
                stepIdx = (stepIdx + 1) % seq.length;
                if (stepIdx == 0) {
                  cyclesDone++;
                  if (cyclesDone >= 4) {
                    timer?.cancel();
                    running = false;
                    widget.api
                        .completeGrounding(
                          mode: mode,
                          cycles: cyclesDone,
                          durationSeconds: tick,
                          sessionId: _currentSessionId ?? '',
                        )
                        .catchError((_) => <String, dynamic>{});
                    setSt(() => phaseText = 'Complete! Well done.');
                    return;
                  }
                }
                stepLeft = seq[stepIdx].$2;
              }
              setSt(() => phaseText = '${seq[stepIdx].$1} ($stepLeft)');
            });
          }

          return AlertDialog(
            title: const Text('Guided Grounding Breath'),
            content: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                SegmentedButton<String>(
                  segments: const [
                    ButtonSegment(value: 'box', label: Text('Box 4-4-4-4')),
                    ButtonSegment(value: '478', label: Text('Vagus 4-7-8')),
                  ],
                  selected: {mode},
                  onSelectionChanged: (s) {
                    timer?.cancel();
                    setSt(() {
                      mode = s.first;
                      running = false;
                      cyclesDone = 0;
                      phaseText = 'Tap Start';
                    });
                  },
                ),
                const SizedBox(height: 22),
                Text(phaseText, style: const TextStyle(fontSize: 20, fontWeight: FontWeight.w600)),
                const SizedBox(height: 8),
                Text('Cycles: $cyclesDone / 4', style: const TextStyle(color: Colors.white60)),
              ],
            ),
            actions: [
              TextButton(
                onPressed: () {
                  timer?.cancel();
                  Navigator.pop(ctx);
                },
                child: const Text('Close'),
              ),
              FilledButton(
                onPressed: toggle,
                child: Text(running ? 'Pause' : 'Start'),
              ),
            ],
          );
        },
      ),
    );
    timer?.cancel();
  }

  Future<void> _openCompanionSettings() async {
    final compCtrl = TextEditingController(text: _companionName);
    var voice = (widget.api.currentUser?['voice_id'] ?? 'en_female').toString();
    var vibe = (widget.api.currentUser?['companion_vibe'] ?? 'auto').toString();
    await showDialog<void>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (_, setSt) => AlertDialog(
          title: const Text('Companion & Voice'),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              TextField(
                controller: compCtrl,
                decoration: const InputDecoration(labelText: 'Companion Name', border: OutlineInputBorder()),
              ),
              const SizedBox(height: 12),
              DropdownButtonFormField<String>(
                initialValue: voice,
                decoration: const InputDecoration(labelText: 'Voice', border: OutlineInputBorder()),
                items: const [
                  DropdownMenuItem(value: 'en_female', child: Text('Indian English (Female)')),
                  DropdownMenuItem(value: 'en_male', child: Text('Indian English (Male)')),
                ],
                onChanged: (v) => setSt(() => voice = v ?? 'en_female'),
              ),
              const SizedBox(height: 12),
              DropdownButtonFormField<String>(
                initialValue: vibe,
                decoration: const InputDecoration(labelText: 'Speaking Style', border: OutlineInputBorder()),
                items: const [
                  DropdownMenuItem(value: 'auto', child: Text('Auto Match')),
                  DropdownMenuItem(value: 'peer_buddy', child: Text('Close Friend')),
                  DropdownMenuItem(value: 'warm_family', child: Text('Warm Family')),
                ],
                onChanged: (v) => setSt(() => vibe = v ?? 'auto'),
              ),
            ],
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Cancel')),
            FilledButton(
              onPressed: () async {
                await widget.api.updatePreferences(
                  companionName: compCtrl.text.trim().isNotEmpty ? compCtrl.text.trim() : null,
                  voiceId: voice,
                  companionVibe: vibe,
                );
                if (mounted) setState(() {});
                if (ctx.mounted) Navigator.pop(ctx);
              },
              child: const Text('Save'),
            ),
          ],
        ),
      ),
    );
    compCtrl.dispose();
  }

  Future<void> _openGuardianPairCode() async {
    try {
      final res = await widget.api.generateGuardianPairCode();
      if (!mounted) return;
      showDialog<void>(
        context: context,
        builder: (_) => AlertDialog(
          title: const Text('One-Time Guardian Link Code'),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              const Text('Share this 6-digit code once inside the Arogya Guardian app:'),
              const SizedBox(height: 16),
              SelectableText(
                res['code'].toString(),
                style: const TextStyle(fontSize: 34, fontWeight: FontWeight.w800, letterSpacing: 6),
              ),
              const SizedBox(height: 8),
              const Text('Expires in 15 minutes · Works once.', style: TextStyle(fontSize: 12, color: Colors.white60)),
            ],
          ),
          actions: [TextButton(onPressed: () => Navigator.pop(context), child: const Text('Done'))],
        ),
      );
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(e.toString().replaceFirst('Exception: ', ''))));
      }
    }
  }

  void _showHelplines() {
    showDialog<void>(
      context: context,
      builder: (_) => AlertDialog(
        title: const Text('Confidential Support Helplines'),
        content: const Text(
          '24/7 confidential support numbers across India:\n\n'
          '• Tele MANAS: 14416 / 1800-891-4416\n'
          '• KIRAN Mental Health: 1800-599-0019\n'
          '• Emergency: 112',
        ),
        actions: [TextButton(onPressed: () => Navigator.pop(context), child: const Text('Close'))],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      drawer: Drawer(
        backgroundColor: const Color(0xFF0E0E11),
        child: SafeArea(
          child: Column(
            children: [
              ListTile(
                title: const Text('Arogya', style: TextStyle(fontSize: 20, fontWeight: FontWeight.w700)),
                subtitle: Text('Hi, $_displayName'),
                trailing: IconButton(icon: const Icon(Icons.add_comment_outlined), onPressed: _createNewSession),
              ),
              const Divider(height: 1),
              Expanded(
                child: ListView.builder(
                  itemCount: _sessions.length,
                  itemBuilder: (_, i) {
                    final s = _sessions[i];
                    final sid = s['session_id'].toString();
                    final title = s['title']?.toString() ?? 'Conversation';
                    return ListTile(
                      selected: sid == _currentSessionId,
                      title: Text(title, maxLines: 1, overflow: TextOverflow.ellipsis),
                      onTap: () {
                        Navigator.pop(context);
                        _selectSession(sid, title);
                      },
                      trailing: IconButton(
                        icon: const Icon(Icons.close, size: 16),
                        onPressed: () async {
                          await widget.api.deleteSession(sid);
                          if (sid == _currentSessionId) {
                            _currentSessionId = null;
                            _messages.clear();
                          }
                          await _loadSessions();
                        },
                      ),
                    );
                  },
                ),
              ),
              const Divider(height: 1),
              ListTile(
                leading: const Icon(Icons.logout),
                title: const Text('Sign Out / Switch Profile'),
                onTap: () async {
                  await widget.api.logout();
                  widget.onSignedOut();
                },
              ),
            ],
          ),
        ),
      ),
      appBar: AppBar(
        title: Text(_currentSessionTitle, maxLines: 1, overflow: TextOverflow.ellipsis),
        actions: [
          IconButton(
            icon: Icon(_speakerOn ? Icons.volume_up : Icons.volume_off),
            tooltip: 'Toggle spoken replies',
            onPressed: () {
              setState(() => _speakerOn = !_speakerOn);
              if (!_speakerOn) _speakerPlayer.stop();
            },
          ),
          PopupMenuButton<String>(
            onSelected: (val) {
              if (val == 'checkin') _openQuickCheckin();
              else if (val == 'grounding') _openGroundingBreath();
              else if (val == 'voice') _openCompanionSettings();
              else if (val == 'pair') _openGuardianPairCode();
              else if (val == 'crisis') _showHelplines();
            },
            itemBuilder: (_) => const [
              PopupMenuItem(value: 'checkin', child: Text('Quick Mood Check-In')),
              PopupMenuItem(value: 'grounding', child: Text('Guided Grounding Breath')),
              PopupMenuItem(value: 'voice', child: Text('Voice & Companion Name')),
              PopupMenuItem(value: 'pair', child: Text('Link Guardian (1-Time Code)')),
              PopupMenuItem(value: 'crisis', child: Text('Emergency Helplines')),
            ],
          ),
        ],
      ),
      body: Column(
        children: [
          Expanded(
            child: _messages.isEmpty
                ? Center(
                    child: Padding(
                      padding: const EdgeInsets.all(24),
                      child: Column(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          const Icon(Icons.favorite_outline, size: 42, color: Colors.white54),
                          const SizedBox(height: 12),
                          Text('Hey $_displayName', style: const TextStyle(fontSize: 22, fontWeight: FontWeight.w700)),
                          const SizedBox(height: 6),
                          Text(
                            '$_companionName is right here. Type anything or start a live voice call.',
                            textAlign: TextAlign.center,
                            style: const TextStyle(color: Colors.white60),
                          ),
                          const SizedBox(height: 18),
                          Wrap(
                            spacing: 8,
                            runSpacing: 8,
                            alignment: WrapAlignment.center,
                            children: [
                              ActionChip(
                                label: const Text('Start a random chat'),
                                onPressed: () => _sendText('Nothing much going on today — start a fun random chat with me.'),
                              ),
                              ActionChip(
                                label: const Text('Let me vent about my day'),
                                onPressed: () => _sendText('Something annoying happened today, let me tell you about it.'),
                              ),
                            ],
                          ),
                        ],
                      ),
                    ),
                  )
                : ListView.builder(
                    controller: _scrollCtrl,
                    padding: const EdgeInsets.all(14),
                    itemCount: _messages.length,
                    itemBuilder: (_, i) {
                      final m = _messages[i];
                      final isUser = m.role == 'user';
                      return Align(
                        alignment: isUser ? Alignment.centerRight : Alignment.centerLeft,
                        child: Container(
                          margin: const EdgeInsets.symmetric(vertical: 5),
                          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                          constraints: const BoxConstraints(maxWidth: 310),
                          decoration: BoxDecoration(
                            color: isUser ? Colors.white : const Color(0xFF17171B),
                            borderRadius: BorderRadius.circular(16),
                            border: isUser ? null : Border.all(color: Colors.white12),
                          ),
                          child: Text(
                            m.text,
                            style: TextStyle(color: isUser ? Colors.black : Colors.white, fontSize: 14.5),
                          ),
                        ),
                      );
                    },
                  ),
          ),
          SafeArea(
            top: false,
            child: Container(
              padding: const EdgeInsets.fromLTRB(12, 8, 12, 10),
              decoration: const BoxDecoration(
                color: Color(0xFF0E0E11),
                border: Border(top: BorderSide(color: Colors.white12)),
              ),
              child: Row(
                children: [
                  Expanded(
                    child: TextField(
                      controller: _msgCtrl,
                      onSubmitted: (_) => _sendText(),
                      decoration: const InputDecoration(
                        isDense: true,
                        hintText: 'Message your companion...',
                        border: OutlineInputBorder(borderRadius: BorderRadius.all(Radius.circular(24))),
                      ),
                    ),
                  ),
                  const SizedBox(width: 8),
                  IconButton.filledTonal(
                    onPressed: _sending ? null : () => _sendText(),
                    icon: const Icon(Icons.arrow_upward),
                  ),
                  const SizedBox(width: 6),
                  IconButton.filled(
                    onPressed: _openLiveVoice,
                    tooltip: 'Live Voice Call',
                    icon: const Icon(Icons.graphic_eq_rounded),
                  ),
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }
}
