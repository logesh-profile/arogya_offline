import 'dart:typed_data';

import 'package:arogya_user_app/l10n/app_strings.dart';
import 'package:arogya_user_app/screens/chat_screen.dart';
import 'package:arogya_user_app/screens/live_voice_screen.dart';
import 'package:arogya_user_app/screens/login_screen.dart';
import 'package:arogya_user_app/services/api_client.dart';
import 'package:arogya_user_app/services/audio_utils.dart';
import 'package:arogya_user_app/services/device_tts_helper.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('Server URL normalizer & WebSocket URL builder handle LAN HTTP and Cloudflare HTTPS', () {
    expect(UserApiClient.normalizeServerUrl('example.trycloudflare.com/'), 'https://example.trycloudflare.com');
    expect(UserApiClient.normalizeServerUrl('http://192.168.1.12:8010/'), 'http://192.168.1.12:8010');

    final client = UserApiClient()..serverUrl = 'https://arogya.example.com';
    expect(
      client.buildWsUrl('/api/ws/voice', {'token': 'usr_abc', 'session_id': 's1'}),
      'wss://arogya.example.com/api/ws/voice?token=usr_abc&session_id=s1',
    );
  });

  test('wrapPcm16AsWav produces valid 24kHz mono RIFF header', () {
    final pcm = Uint8List.fromList([0, 0, 10, 0, 20, 0]);
    final wav = wrapPcm16AsWav(pcm, sampleRate: 24000);
    expect(wav.length, 44 + 6);
    expect(String.fromCharCodes(wav.sublist(0, 4)), 'RIFF');
    expect(String.fromCharCodes(wav.sublist(8, 12)), 'WAVE');
  });

  testWidgets('User LoginScreen & ChatScreen render cleanly without analytics scorecards', (tester) async {
    final api = UserApiClient()..currentUser = {'display_name': 'Maya', 'companion_name': 'Arogya'};
    await tester.pumpWidget(MaterialApp(home: LoginScreen(api: api, onAuthenticated: () {})));
    expect(find.text('Welcome Back'), findsOneWidget);
    expect(find.textContaining('/100'), findsNothing);

    await tester.tap(find.text('New here? Create Profile'));
    await tester.pumpAndSettle();
    expect(find.text('Create Your Space'), findsOneWidget);

    await tester.pumpWidget(MaterialApp(home: ChatScreen(api: api, onSignedOut: () {})));
    expect(find.text('Hey Maya'), findsOneWidget);
    expect(find.textContaining('Scorecard'), findsNothing);
    expect(find.textContaining('Analytics'), findsNothing);
  });

  test('R5 AppStrings supports English, Telugu, Tamil, Hindi & DeviceTts locales', () {
    for (final lang in ['en', 'te', 'ta', 'hi']) {
      final s = AppStrings.of(lang);
      expect(s.t('app_name').isNotEmpty, isTrue);
      expect(s.t('welcome_back').isNotEmpty, isTrue);
      expect(s.t('create_space').isNotEmpty, isTrue);
      expect(s.t('live_voice_title').isNotEmpty, isTrue);
      expect(s.t('end_call').isNotEmpty, isTrue);
      expect(s.t('onboard_1_t').isNotEmpty, isTrue);
      expect(s.t('onboard_4_t').isNotEmpty, isTrue);
      expect(s.t('crisis_body').contains('14416'), isTrue);
      if (lang != 'en') {
        expect(s.t('welcome_back') != AppStrings.of('en').t('welcome_back'), isTrue);
        expect(s.t('live_voice_title') != AppStrings.of('en').t('live_voice_title'), isTrue);
      }
    }
    expect(DeviceTtsHelper.normalizeLocale('te'), 'te-IN');
    expect(DeviceTtsHelper.normalizeLocale('ta-IN'), 'ta-IN');
    expect(DeviceTtsHelper.normalizeLocale('hi'), 'hi-IN');
    expect(DeviceTtsHelper.normalizeLocale('en'), 'en-IN');
  });

  testWidgets('ChatScreen, LoginScreen & LiveVoiceScreen fit 360px mobile viewport & pass accessibility guidelines', (tester) async {
    final handle = tester.ensureSemantics();
    tester.view.physicalSize = const Size(360, 640);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.reset);

    try {
      final api = UserApiClient()..currentUser = {'display_name': 'Maya', 'companion_name': 'Arogya'};
      await tester.pumpWidget(MaterialApp(home: LoginScreen(api: api, onAuthenticated: () {})));
      expect(tester.takeException(), isNull);
      await expectLater(tester, meetsGuideline(androidTapTargetGuideline));
      await expectLater(tester, meetsGuideline(labeledTapTargetGuideline));

      await tester.pumpWidget(MaterialApp(home: ChatScreen(api: api, onSignedOut: () {})));
      expect(tester.takeException(), isNull);
      await expectLater(tester, meetsGuideline(androidTapTargetGuideline));
      await expectLater(tester, meetsGuideline(labeledTapTargetGuideline));

      await tester.pumpWidget(MaterialApp(home: LiveVoiceScreen(api: api, sessionId: 's_test', languagePref: 'te')));
      expect(find.text(AppStrings.of('te').t('live_voice_title')), findsOneWidget);
      expect(tester.takeException(), isNull);
      await expectLater(tester, meetsGuideline(androidTapTargetGuideline));
      await expectLater(tester, meetsGuideline(labeledTapTargetGuideline));
    } finally {
      handle.dispose();
    }
  });
}
