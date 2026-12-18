import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:web_socket_channel/web_socket_channel.dart';

import '../services/guardian_api.dart';
import 'pair_user_screen.dart';

class GuardianDashboardScreen extends StatefulWidget {
  final GuardianApiClient api;
  final VoidCallback onSignedOut;

  const GuardianDashboardScreen({
    super.key,
    required this.api,
    required this.onSignedOut,
  });

  @override
  State<GuardianDashboardScreen> createState() => _GuardianDashboardScreenState();
}

class _GuardianDashboardScreenState extends State<GuardianDashboardScreen> {
  Map<String, dynamic>? _report;
  String? _selectedUserId;
  bool _loading = true;
  bool _wsConnected = false;
  String? _errorMsg;
  WebSocketChannel? _ws;
  StreamSubscription? _wsSub;

  @override
  void initState() {
    super.initState();
    if (widget.api.linkedUsers.isNotEmpty) {
      _selectedUserId = widget.api.linkedUsers.first['user_id']?.toString();
    }
    _loadReport();
    _connectWs();
  }

  @override
  void dispose() {
    _wsSub?.cancel();
    _ws?.sink.close();
    super.dispose();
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
      if (!mounted) return;
      setState(() {
        _report = data;
        _selectedUserId ??= data['linked_user']?['id']?.toString();
        _loading = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _errorMsg = e.toString().replaceFirst('Exception: ', '');
        _loading = false;
      });
    }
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

    return Scaffold(
      appBar: AppBar(
        title: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(profile['user_name']?.toString() ?? 'Guardian Dashboard', style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w700)),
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
                Text(
                  _wsConnected ? 'Live Sync Active' : 'Tap refresh to sync',
                  style: const TextStyle(fontSize: 11, color: Colors.white60),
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
          IconButton(icon: const Icon(Icons.description_outlined), tooltip: 'Full Report (.md)', onPressed: _exportMarkdown),
          PopupMenuButton<String>(
            onSelected: (v) async {
              if (v == 'link') {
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
                      _buildKpiRow(kpis),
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
          const Text('Alerts & Why They Triggered', style: TextStyle(fontSize: 16, fontWeight: FontWeight.w700)),
          const SizedBox(height: 10),
          if (alerts.isEmpty)
            const Text('No distress or safety alerts right now.', style: TextStyle(color: Colors.white60, fontSize: 13))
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
            final quotes = (sym['quotes'] as List? ?? const []).map((e) => e.toString()).toList();
            return Padding(
              padding: const EdgeInsets.only(bottom: 12),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    mainAxisAlignment: MainAxisAlignment.spaceBetween,
                    children: [
                      Text(sym['label']?.toString() ?? 'Indicator', style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600)),
                      Text('${avg.toStringAsFixed(1)}/3 (${sym['quote_count'] ?? 0} quotes)', style: const TextStyle(fontSize: 12, color: Colors.white60)),
                    ],
                  ),
                  const SizedBox(height: 5),
                  LinearProgressIndicator(value: (avg / 3.0).clamp(0.0, 1.0), minHeight: 6),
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
