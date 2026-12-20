import 'dart:convert';
import 'dart:typed_data';
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';

class UserApiClient {
  static const _keyServerUrl = 'arogya_server_url';
  static const _keyToken = 'arogya_user_token';

  String serverUrl = 'http://10.0.2.2:8010';
  String? token;
  Map<String, dynamic>? currentUser;
  bool profilesHiddenForPrivacy = false;

  static String normalizeServerUrl(String raw) {
    var trimmed = raw.trim();
    if (trimmed.isEmpty) return 'http://10.0.2.2:8010';
    if (!trimmed.startsWith('http://') && !trimmed.startsWith('https://')) {
      trimmed = 'https://$trimmed';
    }
    while (trimmed.endsWith('/')) {
      trimmed = trimmed.substring(0, trimmed.length - 1);
    }
    return trimmed;
  }

  String buildWsUrl(String path, [Map<String, String>? query]) {
    final uri = Uri.parse(serverUrl);
    final wsScheme = uri.scheme == 'https' ? 'wss' : 'ws';
    final wsUri = Uri(
      scheme: wsScheme,
      host: uri.host,
      port: uri.hasPort ? uri.port : null,
      path: path,
      queryParameters: query,
    );
    return wsUri.toString();
  }

  Future<void> init() async {
    final prefs = await SharedPreferences.getInstance();
    final savedUrl = prefs.getString(_keyServerUrl);
    if (savedUrl != null && savedUrl.isNotEmpty) {
      serverUrl = normalizeServerUrl(savedUrl);
    }
    token = prefs.getString(_keyToken);
  }

  Future<void> saveServerUrl(String raw) async {
    serverUrl = normalizeServerUrl(raw);
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(_keyServerUrl, serverUrl);
  }

  Future<void> _saveToken(String? nextToken) async {
    token = nextToken;
    final prefs = await SharedPreferences.getInstance();
    if (nextToken == null || nextToken.isEmpty) {
      await prefs.remove(_keyToken);
    } else {
      await prefs.setString(_keyToken, nextToken);
    }
  }

  Map<String, String> _headers([bool jsonBody = true]) {
    final h = <String, String>{};
    if (jsonBody) h['Content-Type'] = 'application/json';
    if (token != null && token!.isNotEmpty) {
      h['Authorization'] = 'Bearer $token';
    }
    return h;
  }

  Future<Map<String, dynamic>> checkHealth() async {
    final res = await http
        .get(Uri.parse('$serverUrl/api/health'), headers: _headers(false))
        .timeout(const Duration(seconds: 6));
    return _decode(res);
  }

  Future<List<Map<String, dynamic>>> fetchProfiles() async {
    final res = await http
        .get(Uri.parse('$serverUrl/api/auth/profiles'), headers: _headers(false))
        .timeout(const Duration(seconds: 8));
    final body = _decode(res);
    profilesHiddenForPrivacy = body['hidden_for_privacy'] == true;
    final list = body['profiles'] as List? ?? const [];
    return list.cast<Map<String, dynamic>>();
  }

  Future<bool> restoreSession() async {
    if (token == null || token!.isEmpty) return false;
    try {
      final res = await http
          .get(Uri.parse('$serverUrl/api/auth/me'), headers: _headers(false))
          .timeout(const Duration(seconds: 8));
      if (res.statusCode != 200) return false;
      final body = _decode(res);
      if (body['authenticated'] == true && body['user'] is Map) {
        currentUser = Map<String, dynamic>.from(body['user'] as Map);
        return true;
      }
      return false;
    } catch (_) {
      return false;
    }
  }

  Future<Map<String, dynamic>> login({
    required String name,
    String? password,
    String? userId,
  }) async {
    final res = await http
        .post(
          Uri.parse('$serverUrl/api/auth/login'),
          headers: _headers(),
          body: jsonEncode({
            'name': name,
            'password': (password != null && password.isNotEmpty) ? password : null,
            if (userId != null) 'user_id': userId,
          }),
        )
        .timeout(const Duration(seconds: 12));
    final body = _decode(res);
    await _saveToken(body['session_token'] as String?);
    currentUser = Map<String, dynamic>.from(body['user'] as Map);
    return body;
  }

  Future<Map<String, dynamic>> signup({
    required String name,
    String? password,
  }) async {
    final res = await http
        .post(
          Uri.parse('$serverUrl/api/auth/signup'),
          headers: _headers(),
          body: jsonEncode({
            'name': name,
            'password': (password != null && password.isNotEmpty) ? password : null,
          }),
        )
        .timeout(const Duration(seconds: 12));
    final body = _decode(res);
    await _saveToken(body['session_token'] as String?);
    currentUser = Map<String, dynamic>.from(body['user'] as Map);
    return body;
  }

  Future<void> logout() async {
    try {
      await http
          .post(Uri.parse('$serverUrl/api/auth/logout'), headers: _headers(false))
          .timeout(const Duration(seconds: 5));
    } catch (_) {}
    currentUser = null;
    await _saveToken(null);
  }

  Future<List<Map<String, dynamic>>> fetchSessions() async {
    final res = await http
        .get(Uri.parse('$serverUrl/api/sessions'), headers: _headers(false))
        .timeout(const Duration(seconds: 10));
    final body = _decode(res);
    final list = body['sessions'] as List? ?? const [];
    return list.cast<Map<String, dynamic>>();
  }

  Future<Map<String, dynamic>> createSession({String title = 'New Conversation'}) async {
    final res = await http
        .post(
          Uri.parse('$serverUrl/api/sessions'),
          headers: _headers(),
          body: jsonEncode({'title': title}),
        )
        .timeout(const Duration(seconds: 10));
    final body = _decode(res);
    return Map<String, dynamic>.from(body['session'] as Map);
  }

  Future<void> renameSession(String sessionId, String title) async {
    final res = await http
        .patch(
          Uri.parse('$serverUrl/api/sessions/${Uri.encodeComponent(sessionId)}'),
          headers: _headers(),
          body: jsonEncode({'title': title}),
        )
        .timeout(const Duration(seconds: 8));
    _decode(res);
  }

  Future<void> deleteSession(String sessionId) async {
    final res = await http
        .delete(
          Uri.parse('$serverUrl/api/sessions/${Uri.encodeComponent(sessionId)}'),
          headers: _headers(false),
        )
        .timeout(const Duration(seconds: 8));
    _decode(res);
  }

  Future<List<Map<String, dynamic>>> fetchMessages(String sessionId) async {
    final res = await http
        .get(
          Uri.parse('$serverUrl/api/sessions/${Uri.encodeComponent(sessionId)}/messages'),
          headers: _headers(false),
        )
        .timeout(const Duration(seconds: 10));
    final body = _decode(res);
    final list = body['messages'] as List? ?? const [];
    return list.cast<Map<String, dynamic>>();
  }

  Future<Map<String, dynamic>> sendTextMessage({
    required String sessionId,
    required String text,
    String? language,
  }) async {
    final res = await http
        .post(
          Uri.parse('$serverUrl/api/chat/text'),
          headers: _headers(),
          body: jsonEncode({
            'session_id': sessionId,
            'text': text,
            if (language != null && language.isNotEmpty) 'language': language,
          }),
        )
        .timeout(const Duration(seconds: 60));
    return _decode(res);
  }

  Future<Map<String, dynamic>> updatePreferences({
    String? companionName,
    String? voiceId,
    String? companionVibe,
    String? languagePref,
  }) async {
    final res = await http
        .patch(
          Uri.parse('$serverUrl/api/auth/preferences'),
          headers: _headers(),
          body: jsonEncode({
            if (companionName != null) 'companion_name': companionName,
            if (voiceId != null) 'voice_id': voiceId,
            if (companionVibe != null) 'companion_vibe': companionVibe,
            if (languagePref != null) 'language_pref': languagePref,
          }),
        )
        .timeout(const Duration(seconds: 10));
    final body = _decode(res);
    if (body['user'] is Map) {
      currentUser = Map<String, dynamic>.from(body['user'] as Map);
    }
    return body;
  }

  Future<Map<String, dynamic>> submitCheckin({
    required int moodScore,
    required int stressScore,
    String note = '',
  }) async {
    final res = await http
        .post(
          Uri.parse('$serverUrl/api/checkin'),
          headers: _headers(),
          body: jsonEncode({
            'mood_score': moodScore,
            'stress_score': stressScore,
            'note': note,
          }),
        )
        .timeout(const Duration(seconds: 10));
    return _decode(res);
  }

  Future<Map<String, dynamic>> completeGrounding({
    required String mode,
    required int cycles,
    required int durationSeconds,
    String sessionId = '',
  }) async {
    final res = await http
        .post(
          Uri.parse('$serverUrl/api/grounding/complete'),
          headers: _headers(),
          body: jsonEncode({
            'mode': mode,
            'cycles_completed': cycles,
            'duration_seconds': durationSeconds,
            'session_id': sessionId,
          }),
        )
        .timeout(const Duration(seconds: 10));
    return _decode(res);
  }

  Future<Map<String, dynamic>> generateGuardianPairCode() async {
    final res = await http
        .post(
          Uri.parse('$serverUrl/api/auth/guardian-pair-code'),
          headers: _headers(false),
        )
        .timeout(const Duration(seconds: 10));
    return _decode(res);
  }

  Future<Map<String, dynamic>> fetchConsent() async {
    final res = await http
        .get(Uri.parse('$serverUrl/api/auth/consent'), headers: _headers(false))
        .timeout(const Duration(seconds: 8));
    return _decode(res);
  }

  Future<Map<String, dynamic>> updateConsent({
    bool? storeAudio,
    bool? escalationNotify,
    String? trustedContactName,
    String? trustedContactEmail,
  }) async {
    final res = await http
        .put(
          Uri.parse('$serverUrl/api/auth/consent'),
          headers: _headers(),
          body: jsonEncode({
            if (storeAudio != null) 'store_audio': storeAudio,
            if (escalationNotify != null) 'escalation_notify': escalationNotify,
            if (trustedContactName != null) 'trusted_contact_name': trustedContactName,
            if (trustedContactEmail != null && trustedContactEmail.trim().isNotEmpty)
              'trusted_contact_email': trustedContactEmail.trim(),
          }),
        )
        .timeout(const Duration(seconds: 10));
    return _decode(res);
  }

  Stream<Uint8List> streamTtsPcm(String text, {String voiceId = 'en_female'}) async* {
    final client = http.Client();
    try {
      final req = http.Request('POST', Uri.parse('$serverUrl/api/tts/stream'));
      req.headers.addAll(_headers());
      req.body = jsonEncode({'text': text, 'voice_id': voiceId, 'emotion': ''});
      final streamed = await client.send(req).timeout(const Duration(seconds: 25));
      if (streamed.statusCode != 200) return;
      await for (final chunk in streamed.stream) {
        if (chunk.isNotEmpty) {
          yield Uint8List.fromList(chunk);
        }
      }
    } catch (_) {
      // Ignore network cancellation or transient TTS drop
    } finally {
      client.close();
    }
  }

  Future<List<int>?> synthesizeWav(String text, {String voiceId = 'en_female'}) async {
    try {
      final res = await http
          .post(
            Uri.parse('$serverUrl/api/tts/synthesize'),
            headers: _headers(),
            body: jsonEncode({'text': text, 'voice_id': voiceId, 'emotion': ''}),
          )
          .timeout(const Duration(seconds: 30));
      if (res.statusCode == 200 && res.bodyBytes.isNotEmpty) {
        return res.bodyBytes;
      }
      return null;
    } catch (_) {
      return null;
    }
  }

  Map<String, dynamic> _decode(http.Response res) {
    final decoded = jsonDecode(utf8.decode(res.bodyBytes));
    final map = decoded is Map ? Map<String, dynamic>.from(decoded) : <String, dynamic>{};
    if (res.statusCode < 200 || res.statusCode >= 300) {
      throw Exception(map['detail']?.toString() ?? 'Request failed (${res.statusCode})');
    }
    return map;
  }
}
