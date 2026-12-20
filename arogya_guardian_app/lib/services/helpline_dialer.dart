import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';

class HelplineInfo {
  final String name;
  final String number;
  final String displayNumber;
  final String scope;
  final bool primary;

  const HelplineInfo({
    required this.name,
    required this.number,
    required this.displayNumber,
    required this.scope,
    this.primary = false,
  });

  factory HelplineInfo.fromMap(Map<dynamic, dynamic> map) {
    final num = (map['number'] ?? '14416').toString().trim();
    return HelplineInfo(
      name: (map['name'] ?? 'Tele-MANAS').toString(),
      number: num.isEmpty ? '14416' : num,
      displayNumber: (map['display_number'] ?? num).toString(),
      scope: (map['scope'] ?? '24/7 Mental Health Support').toString(),
      primary: map['primary'] == true,
    );
  }
}

class HelplineDialer {
  static const MethodChannel _channel = MethodChannel('com.arogya.guardian/helpline');

  static const List<HelplineInfo> defaultHelplines = [
    HelplineInfo(
      name: 'Tele-MANAS (24/7 National Mental Health)',
      number: '14416',
      displayNumber: '14416',
      scope: 'National 24/7 Toll-Free Helpline',
      primary: true,
    ),
    HelplineInfo(
      name: 'KIRAN Mental Health Helpline',
      number: '18005990019',
      displayNumber: '1800-599-0019',
      scope: '24/7 Free Support (India)',
    ),
    HelplineInfo(
      name: 'National Emergency Helpline',
      number: '112',
      displayNumber: '112',
      scope: 'Local Police / Ambulance / Crisis',
    ),
    HelplineInfo(
      name: 'iCall Psychosocial Helpline',
      number: '9152987821',
      displayNumber: '9152987821',
      scope: 'Local Counseling Support (Mon-Sat)',
    ),
  ];

  @visibleForTesting
  static Future<bool> Function(String number)? testDialOverride;

  /// Open the phone dialer pre-filled with [phoneNumber] (defaults to Tele-MANAS 14416).
  static Future<bool> dial([String phoneNumber = '14416']) async {
    final clean = phoneNumber.replaceAll(RegExp(r'[^0-9+]'), '');
    final target = clean.isEmpty ? '14416' : clean;
    if (testDialOverride != null) {
      return await testDialOverride!(target);
    }
    if (kIsWeb) return false;
    try {
      final ok = await _channel.invokeMethod<bool>('dialNumber', {'number': target});
      return ok == true;
    } on MissingPluginException {
      return false;
    } on PlatformException {
      return false;
    }
  }
}
