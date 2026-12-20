import 'dart:convert';

import 'package:firebase_core/firebase_core.dart';
import 'package:firebase_messaging/firebase_messaging.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:flutter_local_notifications/flutter_local_notifications.dart';
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';
import 'package:workmanager/workmanager.dart';

import 'guardian_api.dart';

const String _kAlertChannelId = 'arogya_guardian_alerts';
const String _kAlertChannelName = 'Wellness Alerts';
const String _kWorkTaskUnique = 'arogya_guardian_poll_v1';
const String _kWorkTaskName = 'arogya_guardian_poll_alerts';
const String _kKeyLastAlertId = 'arogya_last_seen_alert_id';
const String _kKeyLastHelplineSig = 'arogya_last_helpline_notif_sig';
const String _kKeyHelplineThreshold = 'arogya_guardian_helpline_threshold';

final FlutterLocalNotificationsPlugin _localNotifications =
    FlutterLocalNotificationsPlugin();

bool _notificationsReady = false;

Future<void> _ensureNotificationsInitialized() async {
  if (_notificationsReady || kIsWeb) return;
  try {
    const androidSettings = AndroidInitializationSettings('@mipmap/ic_launcher');
    const initSettings = InitializationSettings(android: androidSettings);
    await _localNotifications.initialize(initSettings);
    final androidPlugin = _localNotifications
        .resolvePlatformSpecificImplementation<
          AndroidFlutterLocalNotificationsPlugin
        >();
    await androidPlugin?.createNotificationChannel(
      const AndroidNotificationChannel(
        _kAlertChannelId,
        _kAlertChannelName,
        description: 'Urgent emotional support and wellness alerts from Arogya.',
        importance: Importance.max,
      ),
    );
    _notificationsReady = true;
  } on MissingPluginException {
    // Headless widget tests
  } on PlatformException {
    // Ignore
  }
}

Future<void> _showOsNotification({
  required int id,
  required String title,
  required String body,
  bool isCritical = false,
}) async {
  await _ensureNotificationsInitialized();
  try {
    final details = NotificationDetails(
      android: AndroidNotificationDetails(
        _kAlertChannelId,
        _kAlertChannelName,
        channelDescription: 'Guardian wellness and safety alerts.',
        importance: Importance.max,
        priority: Priority.high,
        category: isCritical
            ? AndroidNotificationCategory.alarm
            : AndroidNotificationCategory.status,
      ),
    );
    await _localNotifications.show(
      id,
      title,
      body,
      details,
    );
  } catch (_) {}
}

/// Shared worker executed both by WorkManager (closed/locked polling) and FCM wakeup pings.
Future<bool> checkAndNotifyNewGuardianAlerts({bool fromFcmWakeup = false}) async {
  try {
    final prefs = await SharedPreferences.getInstance();
    final serverUrl = prefs.getString('arogya_guardian_server_url') ?? '';
    final token = prefs.getString('arogya_guardian_token') ?? '';
    if (serverUrl.isEmpty || token.isEmpty) {
      return true;
    }

    final lastSeenId = prefs.getInt(_kKeyLastAlertId) ?? 0;
    final res = await http
        .get(
          Uri.parse('$serverUrl/api/guardian/report'),
          headers: {'Authorization': 'Bearer $token'},
        )
        .timeout(const Duration(seconds: 12));

    if (res.statusCode != 200) {
      if (fromFcmWakeup) {
        await _showOsNotification(
          id: 9001,
          title: 'Arogya Guardian',
          body: 'New wellness update ready — open the app to view privately.',
        );
      }
      return false;
    }

    final body = jsonDecode(utf8.decode(res.bodyBytes));
    if (body is! Map) return true;
    final rawAlerts = body['alerts'] as List? ?? const [];
    final alerts = rawAlerts
        .whereType<Map>()
        .map((m) => Map<String, dynamic>.from(m))
        .where((a) => a['acknowledged'] != true)
        .toList();

    var maxId = lastSeenId;
    final fresh = <Map<String, dynamic>>[];
    for (final a in alerts) {
      final aid = a['id'] is int ? a['id'] as int : int.tryParse('${a['id']}') ?? 0;
      if (aid > maxId) {
        maxId = aid;
      }
      if (aid > lastSeenId) {
        fresh.add(a);
      }
    }

    if (fresh.isNotEmpty) {
      final top = fresh.first;
      final isCrit = top['severity'] == 'critical';
      final uName = (body['user'] is Map ? (body['user']['display_name'] ?? 'User') : 'User').toString();
      final title = isCrit
          ? 'URGENT — $uName: ${top['title'] ?? 'Safety Support'}'
          : '$uName: ${top['title'] ?? 'Wellness Attention'}';
      final reason = (top['reason'] ?? 'Tap to view full details privately.').toString();
      await _showOsNotification(
        id: maxId > 0 ? maxId : 101,
        title: title,
        body: isCrit ? '$reason · Tele-MANAS: 14416' : reason,
        isCritical: isCrit,
      );
      await prefs.setInt(_kKeyLastAlertId, maxId);
    } else {
      // Also notify if overall or any ongoing session score dropped below Guardian's helpline limit
      final threshold = prefs.getInt(_kKeyHelplineThreshold) ?? 55;
      final kpis = body['kpis'] is Map ? Map<String, dynamic>.from(body['kpis'] as Map) : const {};
      final trigger = body['helpline_trigger'] is Map
          ? Map<String, dynamic>.from(body['helpline_trigger'] as Map)
          : const {};
      final lowSess = kpis['lowest_ongoing_wellness'] ?? kpis['latest_session_wellness'];
      final overallScore = kpis['recent_wellness'] ?? kpis['lifetime_wellness'];
      final lowSessNum = lowSess is num ? lowSess.toDouble() : null;
      final overallNum = overallScore is num ? overallScore.toDouble() : null;
      final belowLimit = (lowSessNum != null && lowSessNum <= threshold) ||
          (overallNum != null && overallNum <= threshold) ||
          (trigger['triggered'] == true);
      if (belowLimit) {
        final sig = '${trigger['trigger_source'] ?? 'score'}:${trigger['session_id'] ?? ''}:${lowSessNum?.round() ?? overallNum?.round() ?? threshold}';
        if (prefs.getString(_kKeyLastHelplineSig) != sig) {
          final uName = ((body['linked_user'] as Map?)?['display_name'] ?? 'User').toString();
          await _showOsNotification(
            id: 20416,
            title: 'URGENT — $uName: Tap to call Tele-MANAS (14416)',
            body: (trigger['reason'] ?? 'Wellness dropped below $threshold/100. Open Guardian App for helplines.').toString(),
            isCritical: true,
          );
          await prefs.setString(_kKeyLastHelplineSig, sig);
        }
      } else if (fromFcmWakeup) {
        await _showOsNotification(
          id: 9002,
          title: 'Arogya Guardian',
          body: 'New wellness update ready — tap to review privately.',
        );
      }
    }
    return true;
  } catch (_) {
    if (fromFcmWakeup) {
      await _showOsNotification(
        id: 9003,
        title: 'Arogya Guardian',
        body: 'New wellness update ready — tap to review privately.',
      );
    }
    return false;
  }
}

@pragma('vm:entry-point')
void guardianWorkmanagerCallback() {
  Workmanager().executeTask((taskName, inputData) async {
    await _ensureNotificationsInitialized();
    return await checkAndNotifyNewGuardianAlerts(fromFcmWakeup: false);
  });
}

@pragma('vm:entry-point')
Future<void> guardianFcmBackgroundHandler(RemoteMessage message) async {
  try {
    await Firebase.initializeApp();
  } catch (_) {}
  await _ensureNotificationsInitialized();
  await checkAndNotifyNewGuardianAlerts(fromFcmWakeup: true);
}

class GuardianBackgroundService {
  static bool _initialized = false;

  static Future<void> markAlertSeen(int alertId) async {
    if (alertId <= 0) return;
    try {
      final prefs = await SharedPreferences.getInstance();
      final current = prefs.getInt(_kKeyLastAlertId) ?? 0;
      if (alertId > current) {
        await prefs.setInt(_kKeyLastAlertId, alertId);
      }
    } catch (_) {}
  }

  static Future<void> markAlertsFromReport(Map<String, dynamic>? report) async {
    if (report == null) return;
    final raw = report['alerts'] as List? ?? const [];
    var maxId = 0;
    for (final item in raw) {
      if (item is Map) {
        final aid = item['id'] is int ? item['id'] as int : int.tryParse('${item['id']}') ?? 0;
        if (aid > maxId) maxId = aid;
      }
    }
    if (maxId > 0) {
      await markAlertSeen(maxId);
    }
  }

  static Future<void> init(GuardianApiClient api) async {
    if (_initialized || kIsWeb) return;
    _initialized = true;

    await _ensureNotificationsInitialized();
    try {
      final androidPlugin = _localNotifications
          .resolvePlatformSpecificImplementation<
            AndroidFlutterLocalNotificationsPlugin
          >();
      await androidPlugin?.requestNotificationsPermission();
    } catch (_) {}

    // 1. Always enable zero-cloud Android WorkManager background poll (works on LAN & Cloudflare without Firebase)
    try {
      await Workmanager().initialize(guardianWorkmanagerCallback);
      await Workmanager().registerPeriodicTask(
        _kWorkTaskUnique,
        _kWorkTaskName,
        frequency: const Duration(minutes: 15),
        existingWorkPolicy: ExistingPeriodicWorkPolicy.keep,
        constraints: Constraints(networkType: NetworkType.connected),
      );
    } catch (_) {}

    // 2. Automatically activate instant Firebase FCM blind wakeup whenever google-services.json is configured
    try {
      await Firebase.initializeApp();
      if (Firebase.apps.isNotEmpty) {
        FirebaseMessaging.onBackgroundMessage(guardianFcmBackgroundHandler);
        await FirebaseMessaging.instance.requestPermission();
        FirebaseMessaging.onMessage.listen((_) {
          checkAndNotifyNewGuardianAlerts(fromFcmWakeup: true);
        });
        FirebaseMessaging.instance.onTokenRefresh.listen((newTok) {
          if (newTok.isNotEmpty) {
            api.registerPushToken(newTok);
          }
        });
        await syncPushToken(api);
      }
    } catch (_) {
      // No google-services.json bundled yet — WorkManager + WebSocket handle notifications cleanly.
    }
  }

  static Future<void> syncPushToken(GuardianApiClient api) async {
    if (kIsWeb || api.token == null || api.token!.isEmpty) return;
    try {
      if (Firebase.apps.isEmpty) return;
      final tok = await FirebaseMessaging.instance.getToken();
      if (tok != null && tok.isNotEmpty) {
        await api.registerPushToken(tok);
      }
    } catch (_) {}
  }
}
