import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:web_socket_channel/web_socket_channel.dart';

import '../l10n/guardian_strings.dart';
import '../services/device_tts_helper.dart';
import '../services/guardian_api.dart';
import '../services/guardian_background_service.dart';
import '../services/helpline_dialer.dart';
import 'pair_user_screen.dart';

class GuardianDashboardScreen extends StatefulWidget {
  final GuardianApiClient api;
  final VoidCallback onSignedOut;
  final int autoDialDelaySeconds;

  const GuardianDashboardScreen({
    super.key,
    required this.api,
    required this.onSignedOut,
    this.autoDialDelaySeconds = 4,
  });

  @override
  State<GuardianDashboardScreen> createState() => _GuardianDashboardScreenState();
}

class _GuardianDashboardScreenState extends State<GuardianDashboardScreen> {
  final DeviceTtsHelper _tts = DeviceTtsHelper();
  Map<String, dynamic>? _report;
  String? _selectedUserId;
  bool _loading = true;
  bool _wsConnected = false;
  String? _errorMsg;
  WebSocketChannel? _ws;
  StreamSubscription? _wsSub;
  String _langCode = 'en';
  bool _speaking = false;
  int _helplineThreshold = 55;
  bool _autoDialHelpline = true;
  String _customLocalHelpline = '';
  bool _safetyDialogOpen = false;
  final Set<String> _handledTriggerSigs = <String>{};
  Map<String, dynamic>? _liveTurnSignal;

  GuardianStrings get _gs => GuardianStrings.of(_langCode);

  @override
  void initState() {
    super.initState();
    _loadPreferences();
    if (widget.api.linkedUsers.isNotEmpty) {
      _selectedUserId = widget.api.linkedUsers.first['user_id']?.toString();
    }
    _loadReport();
    _connectWs();
  }

  @override
  void dispose() {
    _tts.stop();
    _wsSub?.cancel();
    _ws?.sink.close();
    super.dispose();
  }

  Future<void> _loadPreferences() async {
    try {
      final prefs = await SharedPreferences.getInstance();
      final saved = prefs.getString('arogya_guardian_lang');
      final thresh = prefs.getInt('arogya_guardian_helpline_threshold');
      final autoDial = prefs.getBool('arogya_guardian_auto_dial_enabled');
      final localNum = prefs.getString('arogya_guardian_local_helpline');
      final handled = prefs.getStringList('arogya_guardian_handled_helplines') ?? const [];
      if (mounted) {
        setState(() {
          if (saved != null && GuardianStrings.supportedCodes.contains(saved)) {
            _langCode = saved;
          }
          if (thresh != null && thresh >= 25 && thresh <= 80) {
            _helplineThreshold = thresh;
          }
          if (autoDial != null) {
            _autoDialHelpline = autoDial;
          }
          if (localNum != null) {
            _customLocalHelpline = localNum;
          }
          _handledTriggerSigs.addAll(handled);
        });
      }
    } catch (_) {}
  }

  Future<void> _setLang(String code) async {
    setState(() => _langCode = code);
    try {
      final prefs = await SharedPreferences.getInstance();
      await prefs.setString('arogya_guardian_lang', code);
    } catch (_) {}
  }

  Future<void> _speakAlertsAndSummary() async {
    if (_speaking) {
      await _tts.stop();
      if (mounted) setState(() => _speaking = false);
      return;
    }
    final profile = (_report?['profile'] as Map?) ?? {};
    final userName = (profile['user_name'] ?? 'User').toString();
    final screening = _report?['screening'] is Map
        ? Map<String, dynamic>.from(_report!['screening'] as Map)
        : null;
    final alerts = ((_report?['alerts'] as List?) ?? const [])
        .map((e) => Map<String, dynamic>.from(e as Map))
        .toList();
    final text = _gs.buildAlertSpeechSummary(
      userName: userName,
      screening: screening,
      alerts: alerts,
    );
    if (mounted) setState(() => _speaking = true);
    await _tts.speak(
      text,
      langCode: _langCode,
      onComplete: () {
        if (mounted) setState(() => _speaking = false);
      },
    );
  }

  void _connectWs() {
    final tok = widget.api.token;
    if (tok == null || tok.isEmpty) return;
    try {
      final url = widget.api.buildWsUrl('/api/ws/guardian', {'token': tok});
      _ws = WebSocketChannel.connect(Uri.parse(url));
      if (mounted) setState(() => _wsConnected = true);
      _wsSub = _ws!.stream.listen(
        (raw) {
          if (raw is! String) return;
          try {
            final msg = Map<String, dynamic>.from(jsonDecode(raw) as Map);
            if (msg['type'] == 'report_updated') {
              if (mounted) {
                setState(() => _liveTurnSignal = msg);
                _maybeTriggerHelplineSupport(wsEvent: msg);
              }
              _loadReport(silent: true);
              final alert = msg['alert'];
              if (alert is Map && mounted) {
                ScaffoldMessenger.of(context).showSnackBar(
                  SnackBar(
                    backgroundColor: alert['severity'] == 'critical' ? Colors.red.shade900 : Colors.amber.shade900,
                    content: Text('${alert['title']}: ${alert['reason']}'),
                    duration: const Duration(seconds: 5),
                  ),
                );
              }
            }
          } catch (_) {}
        },
        onError: (_) {
          if (mounted) setState(() => _wsConnected = false);
        },
        onDone: () {
          if (mounted) setState(() => _wsConnected = false);
        },
      );
    } catch (_) {
      if (mounted) setState(() => _wsConnected = false);
    }
  }

  Future<void> _loadReport({bool silent = false}) async {
    if (!silent && mounted) {
      setState(() {
        _loading = true;
        _errorMsg = null;
      });
    }
    try {
      final data = await widget.api.fetchReport(userId: _selectedUserId);
      GuardianBackgroundService.markAlertsFromReport(data);
      if (!mounted) return;
      setState(() {
        _report = data;
        _selectedUserId ??= data['linked_user']?['id']?.toString();
        _loading = false;
      });
      _maybeTriggerHelplineSupport(wsEvent: _liveTurnSignal);
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _errorMsg = e.toString().replaceFirst('Exception: ', '');
        _loading = false;
      });
    }
  }

  Future<void> _openProfileDialog() async {
    final g = widget.api.currentGuardian ?? <String, dynamic>{};
    final nameCtrl = TextEditingController(text: (g['display_name'] ?? '').toString());
    final phoneCtrl = TextEditingController(text: (g['phone'] ?? '').toString());
    final emailCtrl = TextEditingController(text: (g['email'] ?? '').toString());
    String? dialogErr;
    bool saving = false;

    await showDialog<void>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (_, setSt) => AlertDialog(
          title: const Text('Guardian Profile'),
          content: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                const Text(
                  'Update your phone number or alert email anytime. Urgent wellness alert emails go directly to the email saved here.',
                  style: TextStyle(fontSize: 12, color: Colors.white70),
                ),
                const SizedBox(height: 14),
                TextField(
                  controller: nameCtrl,
                  decoration: const InputDecoration(
                    labelText: 'Guardian Name',
                    border: OutlineInputBorder(),
                    isDense: true,
                  ),
                ),
                const SizedBox(height: 10),
                TextField(
                  controller: phoneCtrl,
                  keyboardType: TextInputType.phone,
                  decoration: const InputDecoration(
                    labelText: 'Phone Number (login ID)',
                    hintText: 'e.g. +91 9876543210',
                    border: OutlineInputBorder(),
                    isDense: true,
                  ),
                ),
                const SizedBox(height: 10),
                TextField(
                  controller: emailCtrl,
                  keyboardType: TextInputType.emailAddress,
                  decoration: const InputDecoration(
                    labelText: 'Alert Email (for free Gmail alerts)',
                    hintText: 'e.g. guardian@gmail.com',
                    border: OutlineInputBorder(),
                    isDense: true,
                  ),
                ),
                if (dialogErr != null) ...[
                  const SizedBox(height: 8),
                  Text(dialogErr!, style: const TextStyle(color: Colors.redAccent, fontSize: 12)),
                ],
              ],
            ),
          ),
          actions: [
            TextButton(
              onPressed: saving ? null : () => Navigator.pop(ctx),
              child: const Text('Cancel'),
            ),
            FilledButton(
              onPressed: saving
                  ? null
                  : () async {
                      setSt(() {
                        saving = true;
                        dialogErr = null;
                      });
                      try {
                        await widget.api.updateProfile(
                          displayName: nameCtrl.text.trim(),
                          phone: phoneCtrl.text.trim(),
                          email: emailCtrl.text.trim(),
                        );
                        if (ctx.mounted) Navigator.pop(ctx);
                        if (mounted) {
                          ScaffoldMessenger.of(context).showSnackBar(
                            const SnackBar(content: Text('Guardian phone & email updated.')),
                          );
                        }
                      } catch (e) {
                        setSt(() {
                          saving = false;
                          dialogErr = e.toString().replaceFirst('Exception: ', '');
                        });
                      }
                    },
              child: saving
                  ? const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2))
                  : const Text('Save'),
            ),
          ],
        ),
      ),
    );
    nameCtrl.dispose();
    phoneCtrl.dispose();
    emailCtrl.dispose();
  }

  Future<void> _exportMarkdown() async {
    try {
      final md = await widget.api.fetchMarkdownReport(userId: _selectedUserId);
      if (!mounted) return;
      showDialog<void>(
        context: context,
        builder: (_) => AlertDialog(
          title: const Text('Full Wellness Report (.md)'),
          content: SizedBox(
            width: 460,
            height: 360,
            child: SingleChildScrollView(child: SelectableText(md, style: const TextStyle(fontSize: 12.5))),
          ),
          actions: [
            TextButton(
              onPressed: () async {
                await Clipboard.setData(ClipboardData(text: md));
                if (mounted) {
                  Navigator.pop(context);
                  ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('Report copied to clipboard.')));
                }
              },
              child: const Text('Copy All'),
            ),
            TextButton(onPressed: () => Navigator.pop(context), child: const Text('Close')),
          ],
        ),
      );
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(e.toString().replaceFirst('Exception: ', ''))));
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final kpis = (_report?['kpis'] as Map?) ?? const {};
    final profile = (_report?['profile'] as Map?) ?? const {};
    final linkedUsers = (_report?['linked_users'] as List? ?? widget.api.linkedUsers).cast<Map<String, dynamic>>();
    final alerts = (_report?['alerts'] as List? ?? const []).cast<Map<String, dynamic>>();
    final symptoms = (_report?['symptoms'] as List? ?? const []).cast<Map<String, dynamic>>();
    final timeline = (_report?['timeline'] as List? ?? const []).cast<Map<String, dynamic>>();
    final checkins = (_report?['checkin_logs'] as List? ?? const []).cast<Map<String, dynamic>>();
    final screening = (_report?['screening'] as Map?)?.cast<String, dynamic>();

    return Scaffold(
      appBar: AppBar(
        title: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              profile['user_name']?.toString() ?? 'Guardian Dashboard',
              overflow: TextOverflow.ellipsis,
              style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w700),
            ),
            Row(
              children: [
                Container(
                  width: 7,
                  height: 7,
                  decoration: BoxDecoration(
                    shape: BoxShape.circle,
                    color: _wsConnected ? Colors.greenAccent : Colors.orangeAccent,
                  ),
                ),
                const SizedBox(width: 6),
                Flexible(
                  child: Text(
                    _wsConnected ? 'Live Sync Active' : 'Tap refresh to sync',
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(fontSize: 11, color: Colors.white60),
                  ),
                ),
              ],
            ),
          ],
        ),
        actions: [
          if (linkedUsers.length > 1)
            DropdownButton<String>(
              value: _selectedUserId,
              underline: const SizedBox(),
              items: linkedUsers
                  .map((u) => DropdownMenuItem(
                        value: u['user_id']?.toString(),
                        child: Text(u['display_name']?.toString() ?? 'User'),
                      ))
                  .toList(),
              onChanged: (val) {
                setState(() => _selectedUserId = val);
                _loadReport();
              },
            ),
          IconButton(
            icon: Icon(_speaking ? Icons.stop_circle_outlined : Icons.volume_up_outlined),
            tooltip: _speaking ? _gs.t('stop_speaking') : _gs.t('speak_summary'),
            onPressed: _speakAlertsAndSummary,
          ),
          PopupMenuButton<String>(
            tooltip: 'Language',
            onSelected: _setLang,
            itemBuilder: (_) => GuardianStrings.supportedCodes
                .map((c) => PopupMenuItem(value: c, child: Text(GuardianStrings.badgeLabel(c))))
                .toList(),
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 6),
              child: Center(
                child: Text(
                  GuardianStrings.badgeLabel(_langCode),
                  style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w700),
                ),
              ),
            ),
          ),
          IconButton(
            icon: const Icon(Icons.health_and_safety_outlined),
            tooltip: _gs.t('helpline_settings'),
            onPressed: _openHelplineSettingsDialog,
          ),
          PopupMenuButton<String>(
            onSelected: (v) async {
              if (v == 'profile') {
                await _openProfileDialog();
              } else if (v == 'export') {
                await _exportMarkdown();
              } else if (v == 'helplines') {
                final activeEval = _evaluateHelplineTrigger(wsEvent: _liveTurnSignal);
                await _openHelplineModal(
                  evaluation: activeEval,
                  allowAutoDial: false,
                );
              } else if (v == 'helpline_settings') {
                await _openHelplineSettingsDialog();
              } else if (v == 'link') {
                await Navigator.push(
                  context,
                  MaterialPageRoute(
                    builder: (_) => PairUserScreen(
                      api: widget.api,
                      onLinked: () {
                        Navigator.pop(context);
                        _loadReport();
                      },
                    ),
                  ),
                );
              } else if (v == 'refresh') {
                _loadReport();
              } else if (v == 'logout') {
                await widget.api.logout();
                widget.onSignedOut();
              }
            },
            itemBuilder: (_) => const [
              PopupMenuItem(value: 'helplines', child: Text('Tele-MANAS (14416) & Helplines')),
              PopupMenuItem(value: 'helpline_settings', child: Text('Helpline & Auto-Call Settings')),
              PopupMenuItem(value: 'export', child: Text('Full Report (.md)')),
              PopupMenuItem(value: 'profile', child: Text('Guardian Profile (Phone & Email)')),
              PopupMenuItem(value: 'refresh', child: Text('Refresh Now')),
              PopupMenuItem(value: 'link', child: Text('Link Another User')),
              PopupMenuItem(value: 'logout', child: Text('Sign Out')),
            ],
          ),
        ],
      ),
      body: _loading
          ? const Center(child: CircularProgressIndicator())
          : _errorMsg != null
              ? Center(
                  child: Padding(
                    padding: const EdgeInsets.all(24),
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Text(_errorMsg!, textAlign: TextAlign.center, style: const TextStyle(color: Colors.redAccent)),
                        const SizedBox(height: 12),
                        FilledButton(onPressed: _loadReport, child: const Text('Retry')),
                      ],
                    ),
                  ),
                )
              : RefreshIndicator(
                  onRefresh: () => _loadReport(),
                  child: ListView(
                    padding: const EdgeInsets.all(16),
                    children: [
                      if (_evaluateHelplineTrigger(wsEvent: _liveTurnSignal) != null) ...[
                        _buildSafetySupportBanner(_evaluateHelplineTrigger(wsEvent: _liveTurnSignal)!),
                        const SizedBox(height: 16),
                      ],
                      _buildKpiRow(kpis),
                      const SizedBox(height: 16),
                      _buildScreeningCard(screening),
                      const SizedBox(height: 16),
                      _buildAlertsSection(alerts),
                      const SizedBox(height: 16),
                      _buildTrajectoryCard(timeline, kpis['baseline_wellness']),
                      const SizedBox(height: 16),
                      _buildSymptomsSection(symptoms),
                      const SizedBox(height: 16),
                      _buildContextSection(profile, checkins),
                      const SizedBox(height: 16),
                      _buildTimelineSection(timeline),
                    ],
                  ),
                ),
    );
  }

  Widget _buildKpiRow(Map kpis) {
    final recent = kpis['recent_wellness'] ?? kpis['lifetime_wellness'] ?? kpis['baseline_wellness'];
    final delta = (kpis['trajectory_delta'] is num) ? (kpis['trajectory_delta'] as num).toDouble() : 0.0;
    final paceLabel = GuardianApiClient.formatVocalPace(kpis['average_voice_bpm']);
    final semi = kpis['average_voice_semitones'];

    return Wrap(
      spacing: 10,
      runSpacing: 10,
      children: [
        _kpiCard(
          'Wellness Score',
          recent != null ? '${(recent as num).round()}/100' : '—',
          '${kpis['trajectory_status'] ?? 'Steady'} (${delta >= 0 ? '+' : ''}${delta.toStringAsFixed(1)} pts)',
        ),
        _kpiCard(
          'Voice & Tone',
          semi != null ? '${(semi as num).toStringAsFixed(2)} st' : 'Text',
          paceLabel,
        ),
        _kpiCard(
          'Activity',
          '${kpis['total_sessions'] ?? 0} chats',
          '${kpis['checkin_count'] ?? 0} check-ins · ${kpis['grounding_count'] ?? 0} breaths',
        ),
      ],
    );
  }

  Widget _kpiCard(String title, String value, String sub) {
    return Container(
      width: 175,
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: const Color(0xFF141418),
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: Colors.white12),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(title, style: const TextStyle(fontSize: 11.5, color: Colors.white60)),
          const SizedBox(height: 6),
          Text(value, style: const TextStyle(fontSize: 22, fontWeight: FontWeight.w700)),
          const SizedBox(height: 4),
          Text(sub, style: const TextStyle(fontSize: 11, color: Colors.white60), maxLines: 2),
        ],
      ),
    );
  }

  Widget _buildScreeningCard(Map<String, dynamic>? screening) {
    final s = screening ?? const {};
    final risk = (s['risk_level'] ?? 'low').toString().toLowerCase();
    final phq9 = (s['phq9_score'] is num) ? (s['phq9_score'] as num).toInt() : 0;
    final phqSev = (s['phq9_severity'] ?? 'Minimal').toString();
    final gad7 = (s['gad7_score'] is num) ? (s['gad7_score'] as num).toInt() : 0;
    final gadSev = (s['gad7_severity'] ?? 'Minimal').toString();
    final speechRate = s['speech_rate_sps'];
    final reasons = (s['reasons'] as List? ?? const []).map((e) => e.toString()).toList();

    final Color riskColor = risk == 'high'
        ? Colors.redAccent
        : (risk == 'moderate' ? Colors.amberAccent : Colors.greenAccent);

    return Container(
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: const Color(0xFF141418),
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: Colors.white12),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              const Expanded(
                child: Text(
                  'Distress Screening (PHQ-9 & GAD-7)',
                  style: TextStyle(fontSize: 16, fontWeight: FontWeight.w700),
                ),
              ),
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
                decoration: BoxDecoration(
                  color: riskColor.withValues(alpha: 0.16),
                  borderRadius: BorderRadius.circular(999),
                  border: Border.all(color: riskColor.withValues(alpha: 0.7)),
                ),
                child: Text(
                  '${risk.toUpperCase()} RISK',
                  style: TextStyle(fontSize: 11, fontWeight: FontWeight.w700, color: riskColor),
                ),
              ),
            ],
          ),
          const SizedBox(height: 12),
          Row(
            children: [
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text('PHQ-9 Depression: $phq9/27 ($phqSev)', style: const TextStyle(fontSize: 12.5)),
                    const SizedBox(height: 4),
                    LinearProgressIndicator(value: (phq9 / 27.0).clamp(0.0, 1.0), minHeight: 6),
                  ],
                ),
              ),
              const SizedBox(width: 14),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text('GAD-7 Anxiety: $gad7/21 ($gadSev)', style: const TextStyle(fontSize: 12.5)),
                    const SizedBox(height: 4),
                    LinearProgressIndicator(value: (gad7 / 21.0).clamp(0.0, 1.0), minHeight: 6),
                  ],
                ),
              ),
            ],
          ),
          if (speechRate != null) ...[
            const SizedBox(height: 8),
            Text(
              'Speech Rate: ${(speechRate as num).toStringAsFixed(1)} syllables/sec',
              style: const TextStyle(fontSize: 11.5, color: Colors.white60),
            ),
          ],
          const SizedBox(height: 10),
          const Text('Reasons Used:', style: TextStyle(fontSize: 12.5, fontWeight: FontWeight.w600, color: Colors.white70)),
          const SizedBox(height: 4),
          if (reasons.isEmpty)
            const Text('Quiet baseline — no screening flags recorded yet.', style: TextStyle(fontSize: 12, color: Colors.white54))
          else
            ...reasons.take(5).map(
              (r) => Padding(
                padding: const EdgeInsets.only(bottom: 3),
                child: Text('• $r', style: const TextStyle(fontSize: 12, color: Colors.white70)),
              ),
            ),
        ],
      ),
    );
  }

  Widget _buildAlertsSection(List<Map<String, dynamic>> alerts) {
    return Container(
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: const Color(0xFF141418),
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: Colors.white12),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Expanded(
                child: Text(_gs.t('alerts_title'), style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w700)),
              ),
              TextButton.icon(
                onPressed: _speakAlertsAndSummary,
                icon: Icon(_speaking ? Icons.stop_circle_outlined : Icons.volume_up_outlined, size: 18),
                label: Text(_speaking ? _gs.t('stop_speaking') : _gs.t('speak_summary'), style: const TextStyle(fontSize: 12)),
              ),
            ],
          ),
          const SizedBox(height: 10),
          if (alerts.isEmpty)
            Text(_gs.t('no_alerts'), style: const TextStyle(color: Colors.white60, fontSize: 13))
          else
            ...alerts.take(8).map((a) {
              final isCrit = a['severity'] == 'critical';
              final acked = a['acknowledged'] == true;
              final quotes = (a['quotes'] as List? ?? const []).map((e) => e.toString()).toList();
              return Container(
                margin: const EdgeInsets.only(bottom: 10),
                padding: const EdgeInsets.all(12),
                decoration: BoxDecoration(
                  color: isCrit ? Colors.red.withValues(alpha: 0.14) : Colors.amber.withValues(alpha: 0.10),
                  borderRadius: BorderRadius.circular(12),
                  border: Border.all(color: isCrit ? Colors.redAccent : Colors.amberAccent.withValues(alpha: 0.5)),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      children: [
                        Expanded(
                          child: Text(
                            a['title']?.toString() ?? 'Alert',
                            style: TextStyle(
                              fontWeight: FontWeight.w700,
                              color: isCrit ? Colors.redAccent.shade100 : Colors.amberAccent,
                            ),
                          ),
                        ),
                        if (!acked)
                          TextButton(
                            onPressed: () async {
                              await widget.api.acknowledgeAlert(a['id'] as int);
                              await _loadReport(silent: true);
                            },
                            child: const Text('Acknowledge'),
                          )
                        else
                          const Text('Seen', style: TextStyle(fontSize: 11, color: Colors.white54)),
                      ],
                    ),
                    Text(a['reason']?.toString() ?? '', style: const TextStyle(fontSize: 12.5)),
                    if (quotes.isNotEmpty) ...[
                      const SizedBox(height: 6),
                      ...quotes.map(
                        (q) => Text(
                          'Words used: "$q"',
                          style: const TextStyle(fontSize: 12, fontStyle: FontStyle.italic, color: Colors.white70),
                        ),
                      ),
                    ],
                  ],
                ),
              );
            }),
        ],
      ),
    );
  }

  Widget _buildTrajectoryCard(List<Map<String, dynamic>> timeline, dynamic baseline) {
    final pts = timeline
        .where((p) => p['wellness'] != null)
        .map((p) => (p['wellness'] as num).toDouble())
        .toList();
    return Container(
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: const Color(0xFF141418),
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: Colors.white12),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Text('Wellness Trajectory (0–100)', style: TextStyle(fontSize: 16, fontWeight: FontWeight.w700)),
          const SizedBox(height: 12),
          SizedBox(
            height: 150,
            width: double.infinity,
            child: pts.isEmpty
                ? const Center(child: Text('No scored sessions yet.', style: TextStyle(color: Colors.white54)))
                : CustomPaint(
                    painter: _TrajectoryPainter(
                      points: pts,
                      baseline: baseline is num ? baseline.toDouble() : null,
                    ),
                  ),
          ),
        ],
      ),
    );
  }

  Widget _buildSymptomsSection(List<Map<String, dynamic>> symptoms) {
    return Container(
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: const Color(0xFF141418),
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: Colors.white12),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Text('Grounded Indicators & Exact Quotes', style: TextStyle(fontSize: 16, fontWeight: FontWeight.w700)),
          const SizedBox(height: 12),
          ...symptoms.map((sym) {
            final avg = (sym['average_score'] is num) ? (sym['average_score'] as num).toDouble() : 0.0;
            final qCount = (sym['quote_count'] is num) ? (sym['quote_count'] as num).toInt() : 0;
            final quotes = (sym['quotes'] as List? ?? const []).map((e) => e.toString()).toList();
            final effectiveAvg = qCount > 0 ? avg : 0.0;
            return Padding(
              padding: const EdgeInsets.only(bottom: 12),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    mainAxisAlignment: MainAxisAlignment.spaceBetween,
                    children: [
                      Expanded(
                        child: Text(sym['label']?.toString() ?? 'Indicator', style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600)),
                      ),
                      Text(
                        qCount > 0
                            ? 'Avg ${effectiveAvg.toStringAsFixed(1)}/3 ($qCount quote${qCount == 1 ? '' : 's'})'
                            : 'No concerns observed',
                        style: TextStyle(
                          fontSize: 12,
                          color: qCount > 0 ? Colors.amberAccent : Colors.white54,
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 5),
                  LinearProgressIndicator(value: (effectiveAvg / 3.0).clamp(0.0, 1.0), minHeight: 6),
                  ...quotes.map(
                    (q) => Padding(
                      padding: const EdgeInsets.only(top: 4),
                      child: Text('"$q"', style: const TextStyle(fontSize: 12, fontStyle: FontStyle.italic, color: Colors.white70)),
                    ),
                  ),
                ],
              ),
            );
          }),
        ],
      ),
    );
  }

  Widget _buildContextSection(Map profile, List<Map<String, dynamic>> checkins) {
    final facts = (profile['personal_facts'] as List? ?? const []).map((e) => e.toString()).toList();
    final stressors = (profile['recurring_stressors'] as List? ?? const []).map((e) => e.toString()).toList();
    return Container(
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: const Color(0xFF141418),
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: Colors.white12),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Text('Personal Context & Mood Check-Ins', style: TextStyle(fontSize: 16, fontWeight: FontWeight.w700)),
          const SizedBox(height: 8),
          Text(profile['key_context']?.toString().isNotEmpty == true ? profile['key_context'].toString() : 'Still learning context.', style: const TextStyle(color: Colors.white70, fontSize: 13)),
          if (stressors.isNotEmpty) ...[
            const SizedBox(height: 10),
            const Text('Recurring Themes:', style: TextStyle(fontSize: 12, color: Colors.white60)),
            const SizedBox(height: 4),
            Wrap(spacing: 6, runSpacing: 6, children: stressors.map((s) => Chip(label: Text(s, style: const TextStyle(fontSize: 11.5)))).toList()),
          ],
          if (facts.isNotEmpty) ...[
            const SizedBox(height: 10),
            const Text('Remembered Details:', style: TextStyle(fontSize: 12, color: Colors.white60)),
            const SizedBox(height: 4),
            Wrap(spacing: 6, runSpacing: 6, children: facts.map((f) => Chip(label: Text(f, style: const TextStyle(fontSize: 11.5)))).toList()),
          ],
          if (checkins.isNotEmpty) ...[
            const SizedBox(height: 10),
            const Text('Recent Mood Check-Ins:', style: TextStyle(fontSize: 12, color: Colors.white60)),
            const SizedBox(height: 4),
            ...checkins.take(5).map((c) {
              final d = c['created_at']?.toString().substring(0, 10) ?? '';
              final note = c['note']?.toString() ?? '';
              return Text(
                '• $d: Mood ${c['mood_score']}/5, Stress ${c['stress_score']}/5${note.isNotEmpty ? ' — "$note"' : ''}',
                style: const TextStyle(fontSize: 12.5, color: Colors.white70),
              );
            }),
          ],
        ],
      ),
    );
  }

  Widget _buildTimelineSection(List<Map<String, dynamic>> timeline) {
    return Container(
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: const Color(0xFF141418),
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: Colors.white12),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Text('Session Log ("Because of What")', style: TextStyle(fontSize: 16, fontWeight: FontWeight.w700)),
          const SizedBox(height: 10),
          if (timeline.isEmpty)
            const Text('No analyzed sessions yet.', style: TextStyle(color: Colors.white60))
          else
            ...timeline.reversed.map((t) {
              final quotes = (t['quotes'] as List? ?? const []).map((e) => e.toString()).toList();
              return Container(
                margin: const EdgeInsets.only(bottom: 10),
                padding: const EdgeInsets.all(12),
                decoration: BoxDecoration(
                  color: Colors.white.withValues(alpha: 0.04),
                  borderRadius: BorderRadius.circular(12),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      mainAxisAlignment: MainAxisAlignment.spaceBetween,
                      children: [
                        Expanded(
                          child: Text(
                            t['title']?.toString() ?? 'Conversation',
                            style: const TextStyle(fontWeight: FontWeight.w600),
                          ),
                        ),
                        Text(
                          t['wellness'] != null ? '${t['wellness']}/100' : '—',
                          style: const TextStyle(fontWeight: FontWeight.w700),
                        ),
                      ],
                    ),
                    const SizedBox(height: 4),
                    Text(
                      '${t['dominant_emotion'] ?? 'Calm'} · ${t['date'] ?? ''} ${t['time'] ?? ''}',
                      style: const TextStyle(fontSize: 11.5, color: Colors.white54),
                    ),
                    const SizedBox(height: 6),
                    Text('Why: ${t['because_of_what'] ?? ''}', style: const TextStyle(fontSize: 12.5, color: Colors.white70)),
                    if (quotes.isNotEmpty) ...[
                      const SizedBox(height: 4),
                      ...quotes.map(
                        (q) => Text('Words: "$q"', style: const TextStyle(fontSize: 12, fontStyle: FontStyle.italic, color: Colors.white60)),
                      ),
                    ],
                  ],
                ),
              );
            }),
        ],
      ),
    );
  }

  Future<void> _saveHandledTriggerSig(String sig) async {
    _handledTriggerSigs.add(sig);
    try {
      final prefs = await SharedPreferences.getInstance();
      final list = _handledTriggerSigs.toList();
      final trimmed = list.length > 40 ? list.sublist(list.length - 40) : list;
      await prefs.setStringList('arogya_guardian_handled_helplines', trimmed);
    } catch (_) {}
  }

  List<HelplineInfo> _buildHelplinesList() {
    final serverList = ((_liveTurnSignal?['helpline_trigger'] as Map?)?['helplines'] ??
            (_report?['helpline_trigger'] as Map?)?['helplines']) as List?;
    final base = serverList != null && serverList.isNotEmpty
        ? serverList.whereType<Map>().map(HelplineInfo.fromMap).toList()
        : List<HelplineInfo>.from(HelplineDialer.defaultHelplines);
    final customNum = _customLocalHelpline.trim();
    if (customNum.isNotEmpty) {
      base.add(
        HelplineInfo(
          name: 'Saved Local Support Contact',
          number: customNum,
          displayNumber: customNum,
          scope: 'Guardian Saved Local Helpline',
        ),
      );
    }
    return base;
  }

  _HelplineTriggerEval? _evaluateHelplineTrigger({Map<String, dynamic>? wsEvent}) {
    final uid = _selectedUserId ?? (_report?['linked_user'] as Map?)?['id']?.toString() ?? 'user';
    final kpis = (_report?['kpis'] as Map?) ?? const {};
    final alerts = (_report?['alerts'] as List? ?? const []).whereType<Map>().toList();
    final screening = ((wsEvent?['screening'] as Map?) ?? (_report?['screening'] as Map?)) ?? const {};
    final helplines = _buildHelplinesList();
    final calmMsg = ((_report?['helpline_trigger'] as Map?)?['calm_message']?.toString().isNotEmpty == true)
        ? (_report?['helpline_trigger'] as Map)['calm_message'].toString()
        : _gs.t('calm_safety_msg');

    // 1. Live or unacknowledged critical alert
    final wsAlert = wsEvent?['alert'] is Map ? wsEvent!['alert'] as Map : null;
    Map? critAlert = (wsAlert != null && wsAlert['severity'] == 'critical') ? wsAlert : null;
    if (critAlert == null) {
      for (final a in alerts) {
        if (a['severity'] == 'critical' && a['acknowledged'] != true) {
          critAlert = a;
          break;
        }
      }
    }
    if (critAlert != null || (wsEvent?['helpline_trigger'] as Map?)?['trigger_source'] == 'critical_alert') {
      final aid = critAlert?['id']?.toString() ?? wsEvent?['session_id']?.toString() ?? 'live';
      final reason = (critAlert?['reason'] ?? 'Immediate crisis safety trigger detected.').toString();
      return _HelplineTriggerEval(
        signature: 'crit:$uid:$aid',
        sourceLabel: 'Critical Safety Alert',
        reason: reason,
        calmMessage: calmMsg,
        helplines: helplines,
      );
    }

    // 2. High-risk PHQ-9 / GAD-7 screening
    if ((screening['risk_level'] ?? '').toString().toLowerCase() == 'high') {
      final phq = screening['phq9_score'] ?? 0;
      final gad = screening['gad7_score'] ?? 0;
      return _HelplineTriggerEval(
        signature: 'scr:$uid:${phq}_$gad',
        sourceLabel: 'High Distress Screening Risk',
        reason: 'PHQ-9 is $phq/27 and GAD-7 is $gad/21 — immediate supportive outreach recommended.',
        calmMessage: calmMsg,
        helplines: helplines,
      );
    }

    // 3. Ongoing / active chat or session wellness score <= _helplineThreshold
    final wsScoreRaw = wsEvent?['wellness_score'];
    final wsScore = wsScoreRaw is num ? wsScoreRaw.toDouble() : null;
    if (wsScore != null && wsScore <= _helplineThreshold) {
      final sid = (wsEvent?['session_id'] ?? 'live').toString();
      final sTitle = (wsEvent?['session_title'] ?? 'Ongoing Conversation').toString();
      final bucket = wsScore <= 30 ? 'crit' : (wsScore <= (_helplineThreshold - 10) ? 'low2' : 'low1');
      return _HelplineTriggerEval(
        signature: 'sess:$uid:$sid:$bucket',
        sourceLabel: 'Ongoing Chat Score (${wsScore.round()}/100)',
        reason: '$sTitle wellness dropped to ${wsScore.round()}/100 (limit <= $_helplineThreshold).',
        calmMessage: calmMsg,
        helplines: helplines,
      );
    }

    double? lowestOngoingScore;
    String? lowestOngoingSid;
    String? lowestOngoingTitle;
    final kLowOngoing = kpis['lowest_ongoing_wellness'];
    if (kLowOngoing is num) {
      lowestOngoingScore = kLowOngoing.toDouble();
      lowestOngoingSid = kpis['lowest_ongoing_session_id']?.toString();
      lowestOngoingTitle = kpis['lowest_ongoing_session_title']?.toString();
    } else {
      final timeline = (_report?['timeline'] as List? ?? const []).whereType<Map>().toList();
      final cutoff = DateTime.now().subtract(const Duration(hours: 24));
      for (final item in timeline.reversed) {
        final w = item['wellness'];
        if (w is! num) continue;
        final laRaw = item['last_active']?.toString() ?? '';
        final dt = DateTime.tryParse(laRaw);
        final isRecent = dt == null ? item == timeline.last : dt.isAfter(cutoff);
        if (isRecent && (lowestOngoingScore == null || w.toDouble() < lowestOngoingScore)) {
          lowestOngoingScore = w.toDouble();
          lowestOngoingSid = item['session_id']?.toString();
          lowestOngoingTitle = item['title']?.toString();
        }
      }
    }
    if (lowestOngoingScore != null && lowestOngoingScore <= _helplineThreshold) {
      final sid = lowestOngoingSid ?? 'active';
      final sTitle = lowestOngoingTitle ?? 'Ongoing Chat';
      final bucket = lowestOngoingScore <= 30
          ? 'crit'
          : (lowestOngoingScore <= (_helplineThreshold - 10) ? 'low2' : 'low1');
      return _HelplineTriggerEval(
        signature: 'sess:$uid:$sid:$bucket',
        sourceLabel: 'Ongoing Chat Score (${lowestOngoingScore.round()}/100)',
        reason: '"$sTitle" wellness dropped to ${lowestOngoingScore.round()}/100 (limit <= $_helplineThreshold).',
        calmMessage: calmMsg,
        helplines: helplines,
      );
    }

    // 4. Overall wellness score <= _helplineThreshold
    final recentW = kpis['recent_wellness'] ?? kpis['lifetime_wellness'];
    if (recentW is num && recentW.toDouble() <= _helplineThreshold) {
      final val = recentW.toDouble();
      final bucket = val <= 35 ? 'low2' : 'low1';
      return _HelplineTriggerEval(
        signature: 'overall:$uid:$bucket',
        sourceLabel: 'Overall Wellness (${val.round()}/100)',
        reason: 'Overall wellness dropped to ${val.round()}/100 (limit <= $_helplineThreshold).',
        calmMessage: calmMsg,
        helplines: helplines,
      );
    }

    return null;
  }

  void _maybeTriggerHelplineSupport({Map<String, dynamic>? wsEvent}) {
    final eval = _evaluateHelplineTrigger(wsEvent: wsEvent);
    if (eval == null || _safetyDialogOpen || _handledTriggerSigs.contains(eval.signature)) {
      return;
    }
    _saveHandledTriggerSig(eval.signature);
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted || _safetyDialogOpen) return;
      _openHelplineModal(evaluation: eval, allowAutoDial: _autoDialHelpline);
    });
  }

  Future<void> _dialHelplineNumber(String number, String label) async {
    final ok = await HelplineDialer.dial(number);
    if (!ok && mounted) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Please dial $label ($number) directly on your phone.')),
      );
    }
  }

  Future<void> _openHelplineModal({
    _HelplineTriggerEval? evaluation,
    required bool allowAutoDial,
  }) async {
    if (!mounted || _safetyDialogOpen) return;
    final eval = evaluation ??
        _HelplineTriggerEval(
          signature: 'manual',
          sourceLabel: 'Support Helplines Ready',
          reason: 'Reach confidential 24/7 crisis support or a local helpline below.',
          calmMessage: _gs.t('calm_safety_msg'),
          helplines: _buildHelplinesList(),
        );
    setState(() => _safetyDialogOpen = true);
    try {
      await showDialog<void>(
        context: context,
        barrierDismissible: true,
        builder: (ctx) => _HelplineSupportDialog(
          gs: _gs,
          evaluation: eval,
          allowAutoDial: allowAutoDial,
          countdownSeconds: widget.autoDialDelaySeconds,
          onDialNumber: (num, name) => _dialHelplineNumber(num, name),
          onSpeakCalmMessage: () => _tts.speak(
            '${eval.reason} ${eval.calmMessage}',
            langCode: _langCode,
          ),
        ),
      );
    } finally {
      if (mounted) {
        setState(() => _safetyDialogOpen = false);
      }
    }
  }

  Future<void> _openHelplineSettingsDialog() async {
    var tempThreshold = _helplineThreshold.toDouble();
    var tempAutoDial = _autoDialHelpline;
    final localCtrl = TextEditingController(text: _customLocalHelpline);

    await showDialog<void>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (_, setSt) => AlertDialog(
          title: Text(_gs.t('helpline_settings')),
          content: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  'Trigger Helpline Below: ${tempThreshold.round()}/100',
                  style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 14),
                ),
                const SizedBox(height: 4),
                const Text(
                  'Triggers Tele-MANAS (14416) & local helplines whenever Overall Wellness or any Ongoing Chat drops at or below this score.',
                  style: TextStyle(fontSize: 12, color: Colors.white70),
                ),
                Slider(
                  value: tempThreshold,
                  min: 30,
                  max: 75,
                  divisions: 9,
                  label: '${tempThreshold.round()}/100',
                  onChanged: (v) => setSt(() => tempThreshold = v),
                ),
                SwitchListTile(
                  contentPadding: EdgeInsets.zero,
                  title: const Text('Auto-Open Dialer (14416)', style: TextStyle(fontSize: 13.5)),
                  subtitle: const Text(
                    'Automatically opens Tele-MANAS (14416) phone dialer after safety message countdown',
                    style: TextStyle(fontSize: 11.5, color: Colors.white60),
                  ),
                  value: tempAutoDial,
                  onChanged: (v) => setSt(() => tempAutoDial = v),
                ),
                const SizedBox(height: 8),
                TextField(
                  controller: localCtrl,
                  keyboardType: TextInputType.phone,
                  decoration: const InputDecoration(
                    labelText: 'Optional Local Counselor / Family Number',
                    hintText: 'e.g. +91 9876543210',
                    border: OutlineInputBorder(),
                    isDense: true,
                  ),
                ),
              ],
            ),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Cancel')),
            FilledButton(
              onPressed: () async {
                final nextThresh = tempThreshold.round();
                final nextLocal = localCtrl.text.trim();
                try {
                  final prefs = await SharedPreferences.getInstance();
                  await prefs.setInt('arogya_guardian_helpline_threshold', nextThresh);
                  await prefs.setBool('arogya_guardian_auto_dial_enabled', tempAutoDial);
                  await prefs.setString('arogya_guardian_local_helpline', nextLocal);
                } catch (_) {}
                if (mounted) {
                  setState(() {
                    _helplineThreshold = nextThresh;
                    _autoDialHelpline = tempAutoDial;
                    _customLocalHelpline = nextLocal;
                  });
                }
                if (ctx.mounted) Navigator.pop(ctx);
                _maybeTriggerHelplineSupport(wsEvent: _liveTurnSignal);
              },
              child: const Text('Save'),
            ),
          ],
        ),
      ),
    );
    localCtrl.dispose();
  }

  Widget _buildSafetySupportBanner(_HelplineTriggerEval eval) {
    final primary = eval.helplines.firstWhere(
      (h) => h.primary,
      orElse: () => HelplineDialer.defaultHelplines.first,
    );
    final secondaryHelplines = eval.helplines.where((h) => !h.primary).take(3).toList();
    return Container(
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: Colors.red.shade900.withValues(alpha: 0.28),
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: Colors.redAccent.shade100.withValues(alpha: 0.7)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              const Icon(Icons.health_and_safety_rounded, color: Colors.redAccent),
              const SizedBox(width: 8),
              Expanded(
                child: Text(
                  _gs.t('safety_title'),
                  style: const TextStyle(fontSize: 15.5, fontWeight: FontWeight.w700, color: Colors.white),
                ),
              ),
            ],
          ),
          const SizedBox(height: 6),
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
            decoration: BoxDecoration(
              color: Colors.redAccent.withValues(alpha: 0.2),
              borderRadius: BorderRadius.circular(999),
            ),
            child: Text(
              eval.sourceLabel,
              style: const TextStyle(fontSize: 11, fontWeight: FontWeight.w700, color: Colors.white),
            ),
          ),
          const SizedBox(height: 8),
          Text(eval.reason, style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: Colors.amberAccent)),
          const SizedBox(height: 6),
          Text(eval.calmMessage, style: const TextStyle(fontSize: 12.5, color: Colors.white70)),
          const SizedBox(height: 12),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              FilledButton.icon(
                style: FilledButton.styleFrom(
                  backgroundColor: Colors.redAccent.shade700,
                  minimumSize: const Size(180, 48),
                ),
                onPressed: () => _dialHelplineNumber(primary.number, primary.name),
                icon: const Icon(Icons.call_rounded),
                label: Text('Call Tele-MANAS (${primary.displayNumber})'),
              ),
              ...secondaryHelplines.map(
                (h) => OutlinedButton.icon(
                  style: OutlinedButton.styleFrom(minimumSize: const Size(130, 48)),
                  onPressed: () => _dialHelplineNumber(h.number, h.name),
                  icon: const Icon(Icons.phone_in_talk_outlined, size: 18),
                  label: Text('${h.displayNumber} · ${h.name.split(' ').first}'),
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }
}

class _HelplineTriggerEval {
  final String signature;
  final String sourceLabel;
  final String reason;
  final String calmMessage;
  final List<HelplineInfo> helplines;

  const _HelplineTriggerEval({
    required this.signature,
    required this.sourceLabel,
    required this.reason,
    required this.calmMessage,
    required this.helplines,
  });
}

class _HelplineSupportDialog extends StatefulWidget {
  final GuardianStrings gs;
  final _HelplineTriggerEval evaluation;
  final bool allowAutoDial;
  final int countdownSeconds;
  final Future<void> Function(String number, String label) onDialNumber;
  final VoidCallback onSpeakCalmMessage;

  const _HelplineSupportDialog({
    required this.gs,
    required this.evaluation,
    required this.allowAutoDial,
    required this.countdownSeconds,
    required this.onDialNumber,
    required this.onSpeakCalmMessage,
  });

  @override
  State<_HelplineSupportDialog> createState() => _HelplineSupportDialogState();
}

class _HelplineSupportDialogState extends State<_HelplineSupportDialog> {
  Timer? _timer;
  late int _secondsLeft;
  bool _autoDialActive = false;
  bool _dialed = false;

  @override
  void initState() {
    super.initState();
    _secondsLeft = widget.countdownSeconds;
    if (widget.allowAutoDial && _secondsLeft > 0) {
      _autoDialActive = true;
      _timer = Timer.periodic(const Duration(seconds: 1), (t) {
        if (!mounted) {
          t.cancel();
          return;
        }
        if (_secondsLeft <= 1) {
          t.cancel();
          setState(() {
            _secondsLeft = 0;
            _autoDialActive = false;
          });
          _triggerPrimaryDial();
        } else {
          setState(() => _secondsLeft -= 1);
        }
      });
    } else if (widget.allowAutoDial && _secondsLeft == 0) {
      WidgetsBinding.instance.addPostFrameCallback((_) => _triggerPrimaryDial());
    }
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  Future<void> _triggerPrimaryDial() async {
    if (_dialed) return;
    _dialed = true;
    final primary = widget.evaluation.helplines.firstWhere(
      (h) => h.primary,
      orElse: () => HelplineDialer.defaultHelplines.first,
    );
    await widget.onDialNumber(primary.number, primary.name);
  }

  void _cancelAutoDial() {
    _timer?.cancel();
    setState(() => _autoDialActive = false);
  }

  @override
  Widget build(BuildContext context) {
    final primary = widget.evaluation.helplines.firstWhere(
      (h) => h.primary,
      orElse: () => HelplineDialer.defaultHelplines.first,
    );
    return AlertDialog(
      backgroundColor: const Color(0xFF1A1416),
      title: Row(
        children: [
          const Icon(Icons.health_and_safety_rounded, color: Colors.redAccent),
          const SizedBox(width: 8),
          Expanded(
            child: Text(widget.gs.t('safety_title'), style: const TextStyle(fontSize: 17)),
          ),
        ],
      ),
      content: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
              decoration: BoxDecoration(
                color: Colors.redAccent.withValues(alpha: 0.16),
                borderRadius: BorderRadius.circular(10),
              ),
              child: Text(
                '${widget.evaluation.sourceLabel}: ${widget.evaluation.reason}',
                style: const TextStyle(fontSize: 12.5, fontWeight: FontWeight.w700, color: Colors.amberAccent),
              ),
            ),
            const SizedBox(height: 10),
            Text(widget.evaluation.calmMessage, style: const TextStyle(fontSize: 13.5, color: Colors.white)),
            if (_autoDialActive) ...[
              const SizedBox(height: 12),
              Container(
                padding: const EdgeInsets.all(10),
                decoration: BoxDecoration(
                  color: Colors.amber.withValues(alpha: 0.14),
                  borderRadius: BorderRadius.circular(10),
                  border: Border.all(color: Colors.amberAccent.withValues(alpha: 0.5)),
                ),
                child: Row(
                  children: [
                    const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2)),
                    const SizedBox(width: 10),
                    Expanded(
                      child: Text(
                        widget.gs.autoDialCountdownText(_secondsLeft, primary.displayNumber),
                        style: const TextStyle(fontSize: 12.5, fontWeight: FontWeight.w600),
                      ),
                    ),
                  ],
                ),
              ),
            ],
            const SizedBox(height: 14),
            Text(
              widget.gs.t('local_helplines'),
              style: const TextStyle(fontSize: 13.5, fontWeight: FontWeight.w700, color: Colors.white70),
            ),
            const SizedBox(height: 8),
            ...widget.evaluation.helplines.map(
              (h) => Container(
                margin: const EdgeInsets.only(bottom: 8),
                padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
                decoration: BoxDecoration(
                  color: h.primary ? Colors.red.withValues(alpha: 0.16) : Colors.white.withValues(alpha: 0.05),
                  borderRadius: BorderRadius.circular(12),
                  border: Border.all(color: h.primary ? Colors.redAccent : Colors.white12),
                ),
                child: Row(
                  children: [
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(h.name, style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w700)),
                          Text(
                            '${h.displayNumber} · ${h.scope}',
                            style: const TextStyle(fontSize: 11.5, color: Colors.white70),
                          ),
                        ],
                      ),
                    ),
                    const SizedBox(width: 8),
                    FilledButton.icon(
                      style: FilledButton.styleFrom(
                        backgroundColor: h.primary ? Colors.redAccent.shade700 : null,
                        minimumSize: const Size(84, 48),
                      ),
                      onPressed: () {
                        _cancelAutoDial();
                        widget.onDialNumber(h.number, h.name);
                      },
                      icon: const Icon(Icons.call_rounded, size: 17),
                      label: Text(widget.gs.t('call_now')),
                    ),
                  ],
                ),
              ),
            ),
          ],
        ),
      ),
      actions: [
        IconButton(
          tooltip: widget.gs.t('speak_summary'),
          onPressed: widget.onSpeakCalmMessage,
          icon: const Icon(Icons.volume_up_outlined),
        ),
        if (_autoDialActive)
          TextButton(
            onPressed: _cancelAutoDial,
            child: Text(widget.gs.t('cancel_auto_dial')),
          ),
        TextButton(
          onPressed: () {
            _cancelAutoDial();
            Navigator.pop(context);
          },
          child: const Text('Close'),
        ),
      ],
    );
  }
}

class _TrajectoryPainter extends CustomPainter {
  final List<double> points;
  final double? baseline;
  _TrajectoryPainter({required this.points, this.baseline});

  @override
  void paint(Canvas canvas, Size size) {
    final gridPaint = Paint()
      ..color = Colors.white12
      ..strokeWidth = 1;
    for (final v in [25, 50, 75, 100]) {
      final y = size.height - (v / 100.0) * size.height;
      canvas.drawLine(Offset(0, y), Offset(size.width, y), gridPaint);
    }
    if (baseline != null) {
      final by = size.height - (baseline!.clamp(0.0, 100.0) / 100.0) * size.height;
      canvas.drawLine(
        Offset(0, by),
        Offset(size.width, by),
        Paint()
          ..color = Colors.amberAccent.withValues(alpha: 0.45)
          ..strokeWidth = 1.2,
      );
    }
    final coords = <Offset>[];
    for (var i = 0; i < points.length; i++) {
      final x = points.length == 1 ? size.width / 2 : (i / (points.length - 1)) * size.width;
      final y = size.height - (points[i].clamp(0.0, 100.0) / 100.0) * size.height;
      coords.add(Offset(x, y));
    }
    if (coords.length > 1) {
      final path = Path()..moveTo(coords.first.dx, coords.first.dy);
      for (var i = 1; i < coords.length; i++) {
        path.lineTo(coords[i].dx, coords[i].dy);
      }
      canvas.drawPath(
        path,
        Paint()
          ..color = Colors.amberAccent
          ..strokeWidth = 2.2
          ..style = PaintingStyle.stroke,
      );
    }
    final dotPaint = Paint()..color = Colors.white;
    for (final pt in coords) {
      canvas.drawCircle(pt, 4, dotPaint);
    }
  }

  @override
  bool shouldRepaint(covariant _TrajectoryPainter oldDelegate) => oldDelegate.points != points;
}
