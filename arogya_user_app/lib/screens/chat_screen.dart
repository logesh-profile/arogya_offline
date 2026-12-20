import 'dart:async';
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../l10n/app_strings.dart';
import '../services/api_client.dart';
import '../services/device_tts_helper.dart';
import '../services/pcm_stream_player.dart';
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
  final PcmStreamPlayer _pcmPlayer = PcmStreamPlayer();
  final DeviceTtsHelper _deviceTts = DeviceTtsHelper();
  int _ttsPlayToken = 0;

  List<Map<String, dynamic>> _sessions = [];
  String? _currentSessionId;
  String _currentSessionTitle = 'New Conversation';
  final List<_ChatMsg> _messages = [];
  bool _sending = false;
  bool _speakerOn = true;
  String _langPref = 'auto';
  String _detectedLang = 'en';

  AppStrings get _s => AppStrings.of(_langPref, detectedLang: _detectedLang);

  @override
  void initState() {
    super.initState();
    _langPref = (widget.api.currentUser?['language_pref'] ?? 'auto').toString();
    _loadLanguageAndOnboarding();
    _loadSessions();
  }

  Future<void> _loadLanguageAndOnboarding() async {
    try {
      final prefs = await SharedPreferences.getInstance();
      final savedLang = prefs.getString('arogya_language_pref');
      final onboardDone = prefs.getBool('arogya_user_onboard_done') ?? false;
      if (!mounted) return;
      setState(() {
        if (savedLang != null && savedLang.isNotEmpty) {
          _langPref = savedLang;
        }
      });
      if (!onboardDone && mounted) {
        WidgetsBinding.instance.addPostFrameCallback((_) {
          if (mounted) _openOnboardingModal(markDoneOnFinish: true);
        });
      }
    } catch (_) {}
  }

  Future<void> _setLanguagePref(String code) async {
    setState(() => _langPref = code);
    try {
      final prefs = await SharedPreferences.getInstance();
      await prefs.setString('arogya_language_pref', code);
    } catch (_) {}
    try {
      await widget.api.updatePreferences(languagePref: code);
    } catch (_) {}
  }

  @override
  void dispose() {
    _ttsPlayToken++;
    _pcmPlayer.stopNow();
    _deviceTts.stop();
    _msgCtrl.dispose();
    _scrollCtrl.dispose();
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
      final res = await widget.api.sendTextMessage(
        sessionId: _currentSessionId!,
        text: text,
        language: _langPref,
      );
      final reply = res['reply_text']?.toString() ?? "I'm right here with you.";
      final newTitle = res['conversation_title']?.toString();
      final respLang = res['language']?.toString();
      final ttsMode = res['tts_mode']?.toString() ?? 'svara';
      final ttsLang = (res['tts_lang'] ?? respLang ?? 'en').toString();

      if (mounted) {
        setState(() {
          if (respLang != null && respLang.isNotEmpty) {
            _detectedLang = respLang;
          }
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
        if (ttsMode == 'device' || (respLang != null && respLang != 'en')) {
          _deviceTts.speak(reply, langCode: ttsLang);
        } else {
          _playTtsReply(reply);
        }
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
    final playToken = ++_ttsPlayToken;
    await _pcmPlayer.stopNow();
    if (!mounted || !_speakerOn || playToken != _ttsPlayToken) return;
    try {
      final voiceId = (widget.api.currentUser?['voice_id'] ?? 'en_female').toString();
      final gen = await _pcmPlayer.startStream();
      var oddByteCarry = -1;
      await for (final rawChunk in widget.api.streamTtsPcm(text, voiceId: voiceId)) {
        if (!mounted || !_speakerOn || playToken != _ttsPlayToken) {
          await _pcmPlayer.stopNow();
          return;
        }
        Uint8List aligned = rawChunk;
        if (oddByteCarry >= 0) {
          final merged = Uint8List(rawChunk.length + 1);
          merged[0] = oddByteCarry;
          merged.setRange(1, merged.length, rawChunk);
          oddByteCarry = -1;
          aligned = merged;
        }
        if (aligned.length.isOdd) {
          oddByteCarry = aligned[aligned.length - 1];
          aligned = Uint8List.sublistView(aligned, 0, aligned.length - 1);
        }
        if (aligned.isNotEmpty) {
          await _pcmPlayer.feed(aligned, gen: gen);
        }
      }
      if (mounted && _speakerOn && playToken == _ttsPlayToken) {
        await _pcmPlayer.finishStream(gen: gen);
      }
    } catch (_) {}
  }

  Future<void> _openLiveVoice() async {
    if (_currentSessionId == null) {
      await _createNewSession();
    }
    if (!mounted || _currentSessionId == null) return;
    _ttsPlayToken++;
    await _pcmPlayer.stopNow();
    await _deviceTts.stop();
    if (!mounted) return;
    await Navigator.of(context).push(
      MaterialPageRoute(
        builder: (_) => LiveVoiceScreen(
          api: widget.api,
          sessionId: _currentSessionId!,
          languagePref: _langPref,
        ),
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
      var consentOn = false;
      String? savedMask;
      try {
        final cRes = await widget.api.fetchConsent();
        final c = cRes['consent'] as Map?;
        consentOn = c?['escalation_notify'] == true;
        final m = c?['trusted_contact_email_masked']?.toString() ?? '';
        if (m.isNotEmpty) savedMask = m;
        // Enable urgent email alerts by default when first opening Link Guardian Code
        // so the visible toggle starts ON while still letting the user opt out at any time.
        if ((c?['consented_at']?.toString() ?? '').isEmpty) {
          consentOn = true;
          await widget.api.updateConsent(escalationNotify: true);
        }
      } catch (_) {}

      final emailCtrl = TextEditingController();
      if (!mounted) {
        emailCtrl.dispose();
        return;
      }
      await showDialog<void>(
        context: context,
        builder: (ctx) => StatefulBuilder(
          builder: (_, setSt) => AlertDialog(
            title: const Text('One-Time Guardian Link Code'),
            content: SingleChildScrollView(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  const Text('Share this 6-digit code once inside the Arogya Guardian app:'),
                  const SizedBox(height: 14),
                  SelectableText(
                    res['code'].toString(),
                    style: const TextStyle(fontSize: 34, fontWeight: FontWeight.w800, letterSpacing: 6),
                  ),
                  const SizedBox(height: 6),
                  const Text('Expires in 15 minutes · Works once.', style: TextStyle(fontSize: 12, color: Colors.white60)),
                  const Divider(height: 22),
                  SwitchListTile(
                    contentPadding: EdgeInsets.zero,
                    title: const Text('Allow Urgent Email Alerts', style: TextStyle(fontSize: 13.5)),
                    subtitle: Text(
                      savedMask != null
                          ? 'Emails linked Guardian + $savedMask on high risk'
                          : 'Emails your linked Guardian (from their Guardian Profile) on high risk',
                      style: const TextStyle(fontSize: 11.5, color: Colors.white60),
                    ),
                    value: consentOn,
                    onChanged: (v) async {
                      setSt(() => consentOn = v);
                      try {
                        await widget.api.updateConsent(
                          escalationNotify: v,
                          trustedContactEmail: emailCtrl.text.trim(),
                        );
                      } catch (err) {
                        setSt(() => consentOn = !v);
                        if (mounted) {
                          ScaffoldMessenger.of(context).showSnackBar(
                            SnackBar(content: Text(err.toString().replaceFirst('Exception: ', ''))),
                          );
                        }
                      }
                    },
                  ),
                  TextField(
                    controller: emailCtrl,
                    keyboardType: TextInputType.emailAddress,
                    decoration: InputDecoration(
                      isDense: true,
                      labelText: 'Optional Backup Email',
                      hintText: savedMask ?? 'parent@gmail.com',
                      border: const OutlineInputBorder(),
                    ),
                  ),
                ],
              ),
            ),
            actions: [
              FilledButton(
                onPressed: () async {
                  if (emailCtrl.text.trim().isNotEmpty || consentOn) {
                    try {
                      await widget.api.updateConsent(
                        escalationNotify: consentOn,
                        trustedContactEmail: emailCtrl.text.trim(),
                      );
                    } catch (_) {}
                  }
                  if (ctx.mounted) Navigator.pop(ctx);
                },
                child: const Text('Done'),
              ),
            ],
          ),
        ),
      );
      emailCtrl.dispose();
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(e.toString().replaceFirst('Exception: ', ''))));
      }
    }
  }

  Future<void> _openLanguagePicker() async {
    await showDialog<void>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(_s.t('language')),
        content: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: AppStrings.supportedCodes.map((code) {
              return ListTile(
                contentPadding: EdgeInsets.zero,
                leading: Icon(
                  _langPref == code ? Icons.radio_button_checked : Icons.radio_button_off,
                ),
                title: Text(AppStrings.languageLabel(code)),
                onTap: () async {
                  Navigator.pop(ctx);
                  await _setLanguagePref(code);
                },
              );
            }).toList(),
          ),
        ),
      ),
    );
  }

  Future<void> _openOnboardingModal({bool markDoneOnFinish = false}) async {
    var step = 0;
    await showDialog<void>(
      context: context,
      barrierDismissible: !markDoneOnFinish,
      builder: (ctx) => StatefulBuilder(
        builder: (_, setSt) {
          final n = step + 1;
          return AlertDialog(
            title: Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                Text('${_s.t('app_name')} · $n / 4', style: const TextStyle(fontSize: 17)),
                TextButton(
                  onPressed: () => Navigator.pop(ctx),
                  child: Text(_s.t('skip')),
                ),
              ],
            ),
            content: SingleChildScrollView(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    _s.t('onboard_${n}_t'),
                    style: const TextStyle(fontSize: 15.5, fontWeight: FontWeight.w700),
                  ),
                  const SizedBox(height: 8),
                  Text(_s.t('onboard_${n}_b'), style: const TextStyle(fontSize: 13.5)),
                ],
              ),
            ),
            actions: [
              if (step > 0)
                TextButton(
                  onPressed: () => setSt(() => step--),
                  child: Text(_s.t('back')),
                ),
              FilledButton(
                onPressed: () {
                  if (step < 3) {
                    setSt(() => step++);
                  } else {
                    Navigator.pop(ctx);
                  }
                },
                child: Text(step < 3 ? _s.t('next') : _s.t('start_talking')),
              ),
            ],
          );
        },
      ),
    );
    if (markDoneOnFinish) {
      try {
        final prefs = await SharedPreferences.getInstance();
        await prefs.setBool('arogya_user_onboard_done', true);
      } catch (_) {}
    }
  }

  void _showHelplines() {
    final s = _s;
    final body = s.t('crisis_body');
    showDialog<void>(
      context: context,
      builder: (_) => AlertDialog(
        title: Text(s.t('crisis_title')),
        content: SingleChildScrollView(
          child: Text(
            '$body\n\n• Tele-MANAS: 14416 / 1800-891-4416\n• KIRAN: 1800-599-0019\n• Emergency: 112',
          ),
        ),
        actions: [
          TextButton.icon(
            onPressed: () => _deviceTts.speak('${s.t('crisis_title')}. $body', langCode: s.langCode),
            icon: const Icon(Icons.volume_up_outlined),
            label: Text(s.t('read_aloud')),
          ),
          TextButton(
            onPressed: () {
              _deviceTts.stop();
              Navigator.pop(context);
            },
            child: Text(s.t('ok_close')),
          ),
        ],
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
                title: Text(_s.t('app_name'), style: const TextStyle(fontSize: 20, fontWeight: FontWeight.w700)),
                subtitle: Text('${_s.t('hi_prefix')} $_displayName'),
                trailing: IconButton(
                  tooltip: _s.t('new_chat'),
                  icon: const Icon(Icons.add_comment_outlined),
                  onPressed: _createNewSession,
                ),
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
                title: Text(_s.t('logout')),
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
          Semantics(
            label: _s.t('language'),
            button: true,
            child: TextButton(
              onPressed: _openLanguagePicker,
              child: Text(
                AppStrings.shortLanguageBadge(_langPref),
                style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w700),
              ),
            ),
          ),
          IconButton(
            icon: Icon(_speakerOn ? Icons.volume_up : Icons.volume_off),
            tooltip: _speakerOn ? _s.t('speaker_on') : _s.t('speaker_off'),
            onPressed: () {
              setState(() => _speakerOn = !_speakerOn);
              if (!_speakerOn) {
                _ttsPlayToken++;
                _pcmPlayer.stopNow();
                _deviceTts.stop();
              }
            },
          ),
          PopupMenuButton<String>(
            onSelected: (val) {
              if (val == 'lang') _openLanguagePicker();
              else if (val == 'tutorial') _openOnboardingModal();
              else if (val == 'checkin') _openQuickCheckin();
              else if (val == 'grounding') _openGroundingBreath();
              else if (val == 'voice') _openCompanionSettings();
              else if (val == 'pair') _openGuardianPairCode();
              else if (val == 'crisis') _showHelplines();
            },
            itemBuilder: (_) => [
              PopupMenuItem(value: 'lang', child: Text(_s.t('language'))),
              PopupMenuItem(value: 'tutorial', child: Text(_s.t('tutorial'))),
              PopupMenuItem(value: 'checkin', child: Text(_s.t('checkin'))),
              PopupMenuItem(value: 'grounding', child: Text(_s.t('grounding'))),
              PopupMenuItem(value: 'voice', child: Text(_s.t('companion_settings'))),
              PopupMenuItem(value: 'pair', child: Text(_s.t('guardian_link'))),
              PopupMenuItem(value: 'crisis', child: Text(_s.t('helplines'))),
            ],
          ),
        ],
      ),
      body: Column(
        children: [
          Expanded(
            child: _messages.isEmpty
                ? Center(
                    child: SingleChildScrollView(
                      padding: const EdgeInsets.all(20),
                      child: Column(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          const Icon(Icons.favorite_outline, size: 42, color: Colors.white54),
                          const SizedBox(height: 12),
                          Text(
                            _s.langCode == 'en'
                                ? 'Hey $_displayName'
                                : '${_s.t('app_name')} · $_displayName',
                            style: const TextStyle(fontSize: 22, fontWeight: FontWeight.w700),
                          ),
                          const SizedBox(height: 6),
                          Text(
                            '$_companionName — ${_s.t('welcome_sub')}',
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
                                label: Text(_s.t('starter_1')),
                                onPressed: () => _sendText(_s.t('starter_1')),
                              ),
                              ActionChip(
                                label: Text(_s.t('starter_2')),
                                onPressed: () => _sendText(_s.t('starter_2')),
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
                      decoration: InputDecoration(
                        isDense: true,
                        hintText: _s.t('type_hint'),
                        border: const OutlineInputBorder(borderRadius: BorderRadius.all(Radius.circular(24))),
                      ),
                    ),
                  ),
                  const SizedBox(width: 8),
                  Semantics(
                    label: _s.t('send_msg'),
                    button: true,
                    child: IconButton.filledTonal(
                      tooltip: _s.t('send_msg'),
                      onPressed: _sending ? null : () => _sendText(),
                      icon: const Icon(Icons.arrow_upward),
                    ),
                  ),
                  const SizedBox(width: 6),
                  Semantics(
                    label: _s.t('start_voice'),
                    button: true,
                    child: IconButton.filled(
                      onPressed: _openLiveVoice,
                      tooltip: _s.t('start_voice'),
                      icon: const Icon(Icons.graphic_eq_rounded),
                    ),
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
