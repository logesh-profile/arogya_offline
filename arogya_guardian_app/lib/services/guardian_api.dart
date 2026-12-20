import 'dart:convert';
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';

class GuardianApiClient {
  static const _keyServerUrl = 'arogya_guardian_server_url';
  static const _keyToken = 'arogya_guardian_token';

  String serverUrl = 'http://10.0.2.2:8010';
  String? token;
  Map<String, dynamic>? currentGuardian;
  List<Map<String, dynamic>> linkedUsers = [];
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

  static String formatVocalPace(dynamic rawBpm) {
    if (rawBpm == null) return 'Steady voice pace';
    final n = num.tryParse(rawBpm.toString());
    if (n == null) return 'Steady voice pace';
    if (n >= 76) return 'Faster vocal pace';
    if (n <= 67) return 'Softer / slower pace';
    return 'Steady voice pace';
  }

  String buildWsUrl(String path, [Map<String, String>? query]) {
    final uri = Uri.parse(serverUrl);
    final wsScheme = uri.scheme == 'https' ? 'wss' : 'ws';
    return Uri(
      scheme: wsScheme,
      host: uri.host,
      port: uri.hasPort ? uri.port : null,
      path: path,
      queryParameters: query,
    ).toString();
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

  Future<List<Map<String, dynamic>>> fetchGuardianProfiles() async {
    final res = await http
        .get(Uri.parse('$serverUrl/api/guardian/profiles'), headers: _headers(false))
        .timeout(const Duration(seconds: 8));
    final body = _decode(res);
    profilesHiddenForPrivacy = body['hidden_for_privacy'] == true;
    return (body['profiles'] as List? ?? const []).cast<Map<String, dynamic>>();
  }

  Future<bool> restoreSession() async {
    if (token == null || token!.isEmpty) return false;
    try {
      final res = await http
          .get(Uri.parse('$serverUrl/api/guardian/me'), headers: _headers(false))
          .timeout(const Duration(seconds: 8));
      if (res.statusCode != 200) return false;
      final body = _decode(res);
      if (body['authenticated'] == true && body['guardian'] is Map) {
        currentGuardian = Map<String, dynamic>.from(body['guardian'] as Map);
        linkedUsers = (body['linked_users'] as List? ?? const []).cast<Map<String, dynamic>>();
        return true;
      }
      return false;
    } catch (_) {
      return false;
    }
  }

  Future<void> _applyAuthResponse(Map<String, dynamic> body) async {
    await _saveToken(body['session_token'] as String?);
    if (body['guardian'] is Map) {
      currentGuardian = Map<String, dynamic>.from(body['guardian'] as Map);
    }
    if (body['linked_users'] is List) {
      linkedUsers = (body['linked_users'] as List)
          .whereType<Map>()
          .map((e) => Map<String, dynamic>.from(e))
          .toList();
    } else {
      linkedUsers = [];
    }
    await restoreSession();
  }

  Future<Map<String, dynamic>> login({
    required String name,
    String? password,
    String? guardianId,
  }) async {
    final res = await http
        .post(
          Uri.parse('$serverUrl/api/guardian/login'),
          headers: _headers(),
          body: jsonEncode({
            'name': name,
            'password': (password != null && password.isNotEmpty) ? password : null,
            if (guardianId != null) 'guardian_id': guardianId,
          }),
        )
        .timeout(const Duration(seconds: 12));
    final body = _decode(res);
    await _applyAuthResponse(body);
    return body;
  }

  Future<Map<String, dynamic>> signup({
    required String name,
    String? phone,
    String? email,
    String? password,
  }) async {
    final res = await http
        .post(
          Uri.parse('$serverUrl/api/guardian/signup'),
          headers: _headers(),
          body: jsonEncode({
            'name': name.trim(),
            if (phone != null && phone.trim().isNotEmpty) 'phone': phone.trim(),
            if (email != null && email.trim().isNotEmpty) 'email': email.trim(),
            'password': (password != null && password.isNotEmpty) ? password : null,
          }),
        )
        .timeout(const Duration(seconds: 12));
    final body = _decode(res);
    await _applyAuthResponse(body);
    return body;
  }

  Future<Map<String, dynamic>> updateProfile({
    String? displayName,
    String? phone,
    String? email,
  }) async {
    final res = await http
        .put(
          Uri.parse('$serverUrl/api/guardian/profile'),
          headers: _headers(),
          body: jsonEncode({
            if (displayName != null) 'display_name': displayName.trim(),
            if (phone != null) 'phone': phone.trim(),
            if (email != null) 'email': email.trim(),
          }),
        )
        .timeout(const Duration(seconds: 10));
    final body = _decode(res);
    if (body['guardian'] is Map) {
      currentGuardian = Map<String, dynamic>.from(body['guardian'] as Map);
    }
    return body;
  }

  Future<void> logout() async {
    try {
      await http
          .post(Uri.parse('$serverUrl/api/guardian/logout'), headers: _headers(false))
          .timeout(const Duration(seconds: 5));
    } catch (_) {}
    currentGuardian = null;
    linkedUsers = [];
    await _saveToken(null);
  }

  Future<Map<String, dynamic>> linkUserWithCode(String code) async {
    final res = await http
        .post(
          Uri.parse('$serverUrl/api/guardian/link'),
          headers: _headers(),
          body: jsonEncode({'code': code}),
        )
        .timeout(const Duration(seconds: 10));
    final body = _decode(res);
    await restoreSession();
    return body;
  }

  Future<Map<String, dynamic>> fetchReport({String? userId}) async {
    final uri = Uri.parse('$serverUrl/api/guardian/report').replace(
      queryParameters: userId != null && userId.isNotEmpty ? {'user_id': userId} : null,
    );
    final res = await http.get(uri, headers: _headers(false)).timeout(const Duration(seconds: 12));
    return _decode(res);
  }

  Future<String> fetchMarkdownReport({String? userId}) async {
    final uri = Uri.parse('$serverUrl/api/guardian/report/download').replace(
      queryParameters: userId != null && userId.isNotEmpty ? {'user_id': userId} : null,
    );
    final res = await http.get(uri, headers: _headers(false)).timeout(const Duration(seconds: 12));
    if (res.statusCode < 200 || res.statusCode >= 300) {
      throw Exception('Failed to export report (${res.statusCode})');
    }
    return utf8.decode(res.bodyBytes);
  }

  Future<void> acknowledgeAlert(int alertId) async {
    final res = await http
        .post(Uri.parse('$serverUrl/api/guardian/alerts/$alertId/ack'), headers: _headers(false))
        .timeout(const Duration(seconds: 8));
    _decode(res);
  }

  Future<void> registerPushToken(String fcmToken) async {
    if (token == null || token!.isEmpty || fcmToken.trim().isEmpty) return;
    try {
      await http
          .post(
            Uri.parse('$serverUrl/api/guardian/push-token'),
            headers: _headers(),
            body: jsonEncode({
              'token': fcmToken.trim(),
              'platform': 'android',
              'provider': 'fcm',
            }),
          )
          .timeout(const Duration(seconds: 8));
    } catch (_) {}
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
