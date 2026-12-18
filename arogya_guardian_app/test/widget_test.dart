import 'package:arogya_guardian_app/screens/guardian_login_screen.dart';
import 'package:arogya_guardian_app/screens/pair_user_screen.dart';
import 'package:arogya_guardian_app/services/guardian_api.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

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
    expect(find.textContaining('Message your companion'), findsNothing);

    await tester.pumpWidget(MaterialApp(home: PairUserScreen(api: api, onLinked: () {})));
    expect(find.text('Link With User App Once'), findsOneWidget);
  });
}
