import 'package:arogya_guardian_app/l10n/guardian_strings.dart';
import 'package:arogya_guardian_app/screens/guardian_dashboard_screen.dart';
import 'package:arogya_guardian_app/screens/guardian_login_screen.dart';
import 'package:arogya_guardian_app/screens/pair_user_screen.dart';
import 'package:arogya_guardian_app/services/device_tts_helper.dart';
import 'package:arogya_guardian_app/services/guardian_api.dart';
import 'package:arogya_guardian_app/services/helpline_dialer.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _FakeGuardianApiClient extends GuardianApiClient {
  final Map<String, dynamic> mockReport;
  _FakeGuardianApiClient(this.mockReport);

  @override
  Future<Map<String, dynamic>> fetchReport({String? userId}) async => mockReport;
}

void main() {
  test('GuardianApiClient URL normalization, WS URI & vocal pace label work without BPM jargon', () {
    expect(GuardianApiClient.normalizeServerUrl('guard.example.com/'), 'https://guard.example.com');
    expect(GuardianApiClient.formatVocalPace(64), 'Softer / slower pace');
    expect(GuardianApiClient.formatVocalPace(70), 'Steady voice pace');
    expect(GuardianApiClient.formatVocalPace(82), 'Faster vocal pace');

    final client = GuardianApiClient()..serverUrl = 'https://guard.example.com';
    expect(
      client.buildWsUrl('/api/ws/guardian', {'token': 'grd_123'}),
      'wss://guard.example.com/api/ws/guardian?token=grd_123',
    );
  });

  testWidgets('GuardianLoginScreen & PairUserScreen render cleanly without overflow or chat composer', (tester) async {
    final api = GuardianApiClient();
    await tester.pumpWidget(MaterialApp(home: GuardianLoginScreen(api: api, onAuthenticated: () {})));
    expect(find.text('Guardian Sign In'), findsOneWidget);
    expect(find.text('Phone Number or Guardian Name'), findsOneWidget);
    expect(find.textContaining('Message your companion'), findsNothing);

    await tester.tap(find.text('New Guardian? Create Account'));
    await tester.pumpAndSettle();
    expect(find.text('Phone Number'), findsOneWidget);
    expect(find.text('Alert Email (optional)'), findsOneWidget);

    await tester.pumpWidget(MaterialApp(home: PairUserScreen(api: api, onLinked: () {})));
    expect(find.text('Link With User App Once'), findsOneWidget);
  });

  test('R5 GuardianStrings multilingual alert readout & DeviceTts locales', () {
    for (final code in GuardianStrings.supportedCodes) {
      final gs = GuardianStrings.of(code);
      final speech = gs.buildAlertSpeechSummary(
        userName: 'Maya',
        screening: {'risk_level': 'high', 'phq9_score': 18, 'gad7_score': 14},
        alerts: [
          {'title': 'Attention', 'reason': 'High distress score'}
        ],
      );
      expect(speech.contains('Maya'), isTrue);
      expect(speech.contains('18'), isTrue);
    }
    expect(DeviceTtsHelper.normalizeLocale('te'), 'te-IN');
    expect(DeviceTtsHelper.normalizeLocale('ta'), 'ta-IN');
    expect(DeviceTtsHelper.normalizeLocale('hi'), 'hi-IN');
  });

  testWidgets('GuardianLoginScreen & PairUserScreen fit 360px mobile viewport & pass accessibility guidelines', (tester) async {
    final handle = tester.ensureSemantics();
    tester.view.physicalSize = const Size(360, 640);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.reset);

    try {
      final api = GuardianApiClient();
      await tester.pumpWidget(MaterialApp(home: GuardianLoginScreen(api: api, onAuthenticated: () {})));
      expect(tester.takeException(), isNull);
      await expectLater(tester, meetsGuideline(androidTapTargetGuideline));
      await expectLater(tester, meetsGuideline(labeledTapTargetGuideline));

      await tester.pumpWidget(MaterialApp(home: PairUserScreen(api: api, onLinked: () {})));
      expect(tester.takeException(), isNull);
      await expectLater(tester, meetsGuideline(androidTapTargetGuideline));
      await expectLater(tester, meetsGuideline(labeledTapTargetGuideline));
    } finally {
      handle.dispose();
    }
  });

  testWidgets('GuardianDashboardScreen auto-triggers Tele-MANAS (14416) & local helplines on ongoing low session score', (tester) async {
    SharedPreferences.setMockInitialValues({});
    final dialed = <String>[];
    HelplineDialer.testDialOverride = (num) async {
      dialed.add(num);
      return true;
    };
    addTearDown(() => HelplineDialer.testDialOverride = null);

    final handle = tester.ensureSemantics();
    tester.view.physicalSize = const Size(360, 740);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.reset);

    try {
      final api = _FakeGuardianApiClient({
        'linked_user': {'id': 'usr_maya', 'display_name': 'Maya'},
        'linked_users': [
          {'user_id': 'usr_maya', 'display_name': 'Maya'}
        ],
        'profile': {'user_name': 'Maya', 'key_context': ''},
        'kpis': {
          'recent_wellness': 78,
          'lifetime_wellness': 78,
          'baseline_wellness': 75,
          'trajectory_delta': 3.0,
          'trajectory_status': 'Steady',
          'lowest_ongoing_wellness': 42,
          'lowest_ongoing_session_id': 'sess_low_1',
          'lowest_ongoing_session_title': 'Late Night Stress',
          'total_sessions': 2,
        },
        'screening': {'risk_level': 'moderate', 'phq9_score': 10, 'gad7_score': 8, 'reasons': []},
        'alerts': const [],
        'timeline': [
          {
            'session_id': 'sess_low_1',
            'title': 'Late Night Stress',
            'wellness': 42,
            'last_active': DateTime.now().toIso8601String(),
            'dominant_emotion': 'Overwhelmed',
            'because_of_what': 'Stress pressure',
          }
        ],
        'symptoms': const [],
        'checkin_logs': const [],
      });

      await tester.pumpWidget(
        MaterialApp(
          home: GuardianDashboardScreen(
            api: api,
            onSignedOut: () {},
            autoDialDelaySeconds: 1,
          ),
        ),
      );
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 200));

      expect(tester.takeException(), isNull);
      expect(find.text('High Risk — Immediate Safety Support'), findsWidgets);
      expect(find.textContaining('14416'), findsWidgets);
      expect(find.textContaining('1800-599-0019'), findsWidgets);
      expect(find.textContaining('112'), findsWidgets);

      // Wait for 1-second automatic dial countdown to fire Tele-MANAS (14416)
      await tester.pump(const Duration(seconds: 1));
      await tester.pump(const Duration(milliseconds: 200));
      expect(dialed, contains('14416'));

      await expectLater(tester, meetsGuideline(androidTapTargetGuideline));
    } finally {
      handle.dispose();
    }
  });
}
