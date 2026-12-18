import 'dart:typed_data';

import 'package:arogya_user_app/screens/chat_screen.dart';
import 'package:arogya_user_app/screens/login_screen.dart';
import 'package:arogya_user_app/services/api_client.dart';
import 'package:arogya_user_app/services/audio_utils.dart';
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

    await tester.pumpWidget(MaterialApp(home: ChatScreen(api: api, onSignedOut: () {})));
    expect(find.text('Hey Maya'), findsOneWidget);
    expect(find.textContaining('Scorecard'), findsNothing);
    expect(find.textContaining('Analytics'), findsNothing);
  });
}
